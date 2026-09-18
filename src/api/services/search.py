"""Search — DUMMY.

Scores by term overlap against title and description, weighted toward the
title, and returns the top K. Not random: "shoes for running joggers" really
does surface running shoes, which is what makes the scaffold demoable.

Real hybrid retrieval replaces `_score_corpus` and nothing above it changes.
"""

import re
import time

import store
from models import SearchResponse, SearchResult

# Dropped before scoring so a conversational query is not diluted by filler.
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "best", "but", "by", "can",
    "could", "do", "find", "for", "from", "get", "give", "good", "has", "have",
    "i", "in", "is", "it", "looking", "me", "my", "need", "of", "on", "or",
    "please", "recommend", "show", "some", "something", "that", "the", "to",
    "want", "what", "which", "with", "would", "you", "your",
}

TITLE_WEIGHT = 2.0
DESCRIPTION_WEIGHT = 0.9


def _tokens(text: str) -> set[str]:
    """Lowercase word tokens, crudely singularised so `shoes` matches `shoe`."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words}


def _score_corpus(query: str, k: int) -> list[SearchResult]:
    # TODO(logic): replace with the real hybrid Elasticsearch query — BM25 over
    # title/description plus kNN over the embedding, fused by RRF. Keep the
    # return shape and the caller needs no change.
    terms = _tokens(query) - STOPWORDS
    if not terms:
        return []

    ceiling = TITLE_WEIGHT * len(terms)
    scored: list[SearchResult] = []

    for product in store.products:
        title_terms = _tokens(product.title)
        body_terms = _tokens(product.description)

        raw = 0.0
        for term in terms:
            if term in title_terms:
                raw += TITLE_WEIGHT
            elif term in body_terms:
                raw += DESCRIPTION_WEIGHT

        if raw <= 0:
            continue

        scored.append(
            SearchResult(
                product_id=product.product_id,
                title=product.title,
                description=product.description,
                score=round(min(raw / ceiling, 1.0), 3),
            )
        )

    scored.sort(key=lambda r: r.score, reverse=True)
    return scored[:k]


def _answer_line(query: str, hits: int) -> str:
    """One restrained sentence, templated from the query and the hit count.
    Nothing is generated — there is no model in this path."""
    if hits == 0:
        return f'Nothing in the index matches "{query}" yet.'
    return (
        f'{hits} of {len(store.products)} indexed products match "{query}", '
        "closest first."
    )


def run_search(query: str) -> SearchResponse:
    k = store.settings.k
    started = time.perf_counter()
    results = _score_corpus(query, k)
    took_ms = max(1, round((time.perf_counter() - started) * 1000))

    return SearchResponse(
        query=query,
        answer=_answer_line(query, len(results)),
        results=results,
        took_ms=took_ms,
        k=k,
    )
