import time

from fastapi import APIRouter, Depends, HTTPException, status

from deps import get_role
from models import AssistRequest, AssistResponse, SearchRequest, SearchResponse
from services import assist, elastic
from services.embedding import EmbeddingError
from services.search import run_search

router = APIRouter(tags=["search"])


@router.post("/search", response_model=SearchResponse)
def search(body: SearchRequest, _role=Depends(get_role)) -> SearchResponse:
    """Any role may search. K comes from settings, never from the caller.

    A sync def: this blocks on the encoder and on Elasticsearch, and on the event
    loop that would stall every other request for the duration. The first query
    after a restart also pays the model load, which is tens of seconds.
    """
    try:
        return run_search(body.query, mode=body.mode)
    except EmbeddingError as error:
        # 503, not 500: the query is fine, the encoder is not available yet.
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error
    except elastic.SearchError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(error)) from error


@router.post("/search/assist", response_model=AssistResponse)
def search_assist(body: AssistRequest, _role=Depends(get_role)) -> AssistResponse:
    """Search, then summarise the results, pitch each product and link it.

    Separate from `/search` rather than folded into it: this adds a Bedrock call
    on top of retrieval, so putting it inline would charge every search for
    something only some callers want, and would hide the retrieval latency the
    benchmark path exists to measure.
    """
    started = time.perf_counter()
    try:
        found = run_search(body.query, mode=body.mode)
        result = assist.explain(body.query, found.results)
    except EmbeddingError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error
    except elastic.SearchError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(error)) from error
    except assist.AssistError as error:
        # 503: retrieval succeeded, only the assistance layer is unavailable.
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error

    return AssistResponse(
        query=body.query,
        took_ms=int(round((time.perf_counter() - started) * 1000)),
        **result,
    )
