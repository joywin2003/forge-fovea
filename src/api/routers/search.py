from fastapi import APIRouter, Depends, HTTPException, status

from deps import get_role
from models import SearchRequest, SearchResponse
from services import elastic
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
