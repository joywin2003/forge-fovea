"""Shopping copy over a result set: a summary, an explanation, and a pitch.

Two jobs, deliberately kept apart because they have very different failure modes.

**Links are computed, not retrieved.** The index is Amazon's ESCI dataset and
``product_id`` is an ASIN, so the canonical URL is pure string formatting. Asking
a model to find it would be slower, cost money, and could hallucinate a URL for a
product that is already sitting in the result set.

**The copy is grounded in the retrieved documents.** Claude on Bedrock is given
the titles and descriptions Elasticsearch returned and writes about *those*. It
is never asked to recall anything about the product from training data, because
a pitch for a slightly different listing than the one that was ranked is worse
than no pitch at all — it quietly severs the link between retrieval quality and
what the shopper reads.

Selling honestly is a real constraint, not a disclaimer. The catalogue text has
no price, no rating, no stock and no delivery estimate, so the model is told to
sell on what the text actually supports and to never invent those fields. A
confident invented price is the one failure mode that turns a demo into a
liability, so ``SYSTEM`` states it and the prompt repeats it.

ESCI is a 2022 snapshot, so some ASINs are delisted. A URL is still returned —
the shopper wants somewhere to go — but nothing here claims the listing is live.
"""

import json
import os
import re

# Claude on Bedrock, via the same Converse API the query generator uses. Opus is
# overkill for a paragraph of shopping copy and its latency shows on a page the
# user is waiting on, so this path defaults to Sonnet.
#
# `or` rather than a get() default: a variable present but empty is the normal
# state of a .env copied from .env.example, and `get(key, default)` only falls
# back when the key is absent entirely. An empty modelId reaches Bedrock as a
# parameter validation error rather than anything that names the cause.
#
# The `us.` prefix is the cross-region inference profile and is not optional:
# the bare `anthropic.claude-sonnet-4-6` is rejected with "on-demand throughput
# isn't supported". Verified against this account: Sonnet 4.6 answers in ~1.0s
# where Sonnet 4.5 takes ~1.7s, on a page the shopper is waiting on.
BEDROCK_MODEL = os.environ.get("ASSIST_MODEL") or "us.anthropic.claude-sonnet-4-6"
BEDROCK_REGION = os.environ.get("AWS_REGION") or "us-east-1"

# How many of the ranked products to write about. Every one costs input tokens
# and the shopper reads the top few, so this is a cost ceiling as much as a UI
# choice.
MAX_PRODUCTS = 5

# `or` for the same reason as BEDROCK_MODEL: AMAZON_MARKETPLACE= is present and
# empty in a fresh .env, and an empty host would build https:///dp/<asin>.
AMAZON_MARKETPLACE = os.environ.get("AMAZON_MARKETPLACE") or "www.amazon.com"

SYSTEM = (
    "You write shopping copy for an e-commerce search page. You are given the "
    "products a retrieval system returned, and nothing else. Ground every claim "
    "in the product text you are given. You may be enthusiastic, but you may "
    "not invent: never state a price, rating, review count, delivery time or "
    "stock level, because none of those are in your input. If a detail is not "
    "in the text, do not assert it."
)


class AssistError(Exception):
    """Copy could not be produced. Surfaces as 503, never a 500."""


def product_url(product_id: str) -> str:
    """The canonical listing URL for an ASIN.

    Computed rather than looked up. Note this is not a liveness check: a URL is
    returned for delisted products too, because the caller still wants somewhere
    to send the shopper.
    """
    return f"https://{AMAZON_MARKETPLACE}/dp/{product_id}"


def bedrock_client():
    """A Converse client, or AssistError explaining which variable is missing."""
    try:
        import boto3
    except ImportError as error:
        raise AssistError("boto3 is required for assistance: pip install boto3") from error

    # The Bedrock API key is a bearer token, which botocore reads from this
    # variable instead of searching for SigV4 credentials. Note an ``ABSK...``
    # key belongs here and NOT in AWS_SECRET_ACCESS_KEY: it is not a SigV4
    # secret, and putting it there sends boto3 down the SigV4 path with no
    # access key and fails somewhere far less legible than this check.
    if not os.environ.get("AWS_BEARER_TOKEN_BEDROCK") and not os.environ.get("AWS_ACCESS_KEY_ID"):
        raise AssistError("set AWS_BEARER_TOKEN_BEDROCK in .env to use assistance")
    return boto3.client("bedrock-runtime", region_name=BEDROCK_REGION)


def _product_block(results: list) -> str:
    lines = []
    for result in results[:MAX_PRODUCTS]:
        description = (result.description or "").strip()
        if len(description) > 600:
            description = description[:600] + "..."
        lines.append(
            f"[{result.product_id}] {result.title}\n"
            f"   {description or '(no description indexed)'}"
        )
    return "\n".join(lines)


def _parse(reply: str, valid: set[str]) -> dict:
    """The model's JSON, tolerating a stray fence or preamble.

    Pitches are keyed by product id rather than position so a reply that omits
    or reorders a product still attaches each line to the right one.
    """
    try:
        parsed = json.loads(reply)
    except ValueError:
        match = re.search(r"\{.*\}", reply, re.DOTALL)
        if not match:
            raise
        parsed = json.loads(match.group(0))

    pitches = {}
    for entry in parsed.get("pitches", []):
        product_id = str(entry.get("id", "")).strip()
        pitch = str(entry.get("pitch", "")).strip()
        if product_id in valid and pitch:
            pitches[product_id] = pitch
    return {
        "summary": str(parsed.get("summary", "")).strip(),
        "pitches": pitches,
        "best_id": str(parsed.get("best_id", "")).strip(),
        "best_reason": str(parsed.get("best_reason", "")).strip(),
    }


def explain(query: str, results: list) -> dict:
    """Summarise a result set, explain the match, and pitch each product."""
    if not results:
        return {
            "explanation": f'Nothing in the index matches "{query}", so there is nothing to describe.',
            "products": [],
            "best_product_id": None,
            "best_reason": "",
        }

    shortlist = results[:MAX_PRODUCTS]
    valid = {result.product_id for result in shortlist}

    prompt = (
        f'A shopper searched for: "{query}"\n\n'
        f"The catalogue returned these products, best match first:\n"
        f"{_product_block(shortlist)}\n\n"
        "Reply with JSON only, no prose outside it, in exactly this shape:\n"
        "{\n"
        '  "summary": "2-3 sentences: what these results have in common and why '
        'they answer the search.",\n'
        '  "pitches": [{"id": "<product id>", "pitch": "one persuasive sentence '
        'selling this specific product on what its text actually says"}],\n'
        '  "best_id": "<the product id that best fits the search>",\n'
        '  "best_reason": "one sentence on why that one wins"\n'
        "}\n\n"
        "Include a pitch for every product listed, using its exact bracketed id. "
        "Sell on concrete attributes present in the text - material, fit, use "
        "case, features. Do not mention price, ratings, reviews, shipping or "
        "stock: they are not in your input."
    )

    client = bedrock_client()
    try:
        response = client.converse(
            modelId=BEDROCK_MODEL,
            system=[{"text": SYSTEM}],
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 1200, "temperature": 0.4},
        )
    except Exception as error:  # noqa: BLE001 - throttling, auth and model errors alike
        raise AssistError(f"Bedrock call failed: {error}") from error

    reply = "".join(
        block.get("text", "") for block in response["output"]["message"]["content"]
    ).strip()

    try:
        parsed = _parse(reply, valid)
    except ValueError:
        # A malformed reply still carries the useful part. Degrading to the raw
        # text beats failing the request over a missing brace.
        parsed = {"summary": reply, "pitches": {}, "best_id": "", "best_reason": ""}

    products = [
        {
            "product_id": result.product_id,
            "title": result.title,
            "url": product_url(result.product_id),
            "pitch": parsed["pitches"].get(result.product_id, ""),
        }
        for result in shortlist
    ]

    return {
        "explanation": parsed["summary"],
        "products": products,
        # Only honoured if the model named a product that was actually returned.
        "best_product_id": parsed["best_id"] if parsed["best_id"] in valid else None,
        "best_reason": parsed["best_reason"],
    }
