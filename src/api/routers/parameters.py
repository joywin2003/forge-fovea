from fastapi import APIRouter

from deps import RequireAdmin
from models import ParametersResponse
import store

router = APIRouter(tags=["parameters"])


@router.get("/parameters", response_model=ParametersResponse)
def get_parameters(_role: RequireAdmin) -> ParametersResponse:
    """Read-only. Whatever the backend settled on during tuning; the UI displays
    it and offers no controls over any of it."""
    # TODO(logic): read the live tuned parameters from wherever the backend
    # persists them instead of process state.
    return ParametersResponse(
        parameters=store.parameters,
        tuned_at=store.parameters_tuned_at,
        tuned_from_job=store.parameters_tuned_from_job,
    )
