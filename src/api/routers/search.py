from fastapi import APIRouter, Depends

from deps import get_role
from models import SearchRequest, SearchResponse
from services.search import run_search

router = APIRouter(tags=["search"])


@router.post("/search", response_model=SearchResponse)
def search(body: SearchRequest, _role=Depends(get_role)) -> SearchResponse:
    """Any role may search. K comes from settings, never from the caller."""
    return run_search(body.query)
