from fastapi import APIRouter, HTTPException, status

from deps import RequireAdmin

router = APIRouter(tags=["benchmarks"])


@router.get("/benchmarks", status_code=status.HTTP_501_NOT_IMPLEMENTED)
def get_benchmarks(_role: RequireAdmin) -> None:
    """Declared so the shape of the surface is visible, never called by the UI.
    recall@10, p95 latency and cost-per-query land here later."""
    # TODO(logic): run the benchmark suite and return its report.
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="benchmarks not wired yet",
    )
