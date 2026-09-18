from fastapi import APIRouter, HTTPException, status

from deps import RequireAdmin
from models import DocumentsResponse, IngestAccepted, IngestRequest, JobStatus
from services import ingest
import store

router = APIRouter(prefix="/documents", tags=["documents"])

SAMPLE_SIZE = 5


@router.get("", response_model=DocumentsResponse)
def list_documents(_role: RequireAdmin) -> DocumentsResponse:
    """What is currently indexed, plus lifetime spend for the index."""
    # TODO(logic): read the count and a sample straight off the Elasticsearch
    # index rather than process state.
    return DocumentsResponse(
        count=len(store.products),
        sample=store.products[:SAMPLE_SIZE],
        embedding_model=store.EMBEDDING_MODEL,
        dims=store.EMBEDDING_DIMS,
        total_cost_usd=store.total_cost_usd,
    )


@router.post("", response_model=IngestAccepted, status_code=status.HTTP_202_ACCEPTED)
async def create_documents(body: IngestRequest, _role: RequireAdmin) -> IngestAccepted:
    """One trigger for the whole pipeline. Returns immediately with a job id;
    embedding, indexing and tuning all happen inside the job.

    Async so the ingest task attaches to the running loop rather than to a
    threadpool worker that has none."""
    job = ingest.start_job(body.documents, body.callback_url)
    return IngestAccepted(job_id=job.job_id, status=job.status)


@router.get("/jobs/{job_id}", response_model=JobStatus)
def get_job(job_id: str, _role: RequireAdmin) -> JobStatus:
    """Polled every 500ms by the upload panel while a job runs."""
    job = store.jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="unknown job")
    return job
