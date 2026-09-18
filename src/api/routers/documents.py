from fastapi import APIRouter, HTTPException, status

from deps import RequireAdmin
from models import DocumentsResponse, IngestAccepted, IngestRequest, JobStatus, Product
from services import elastic, ingest
import store

router = APIRouter(prefix="/documents", tags=["documents"])

SAMPLE_SIZE = 5


@router.get("", response_model=DocumentsResponse)
def list_documents(_role: RequireAdmin) -> DocumentsResponse:
    """What is currently indexed, plus lifetime spend for the index.

    Read off Elasticsearch, with the in-process corpus as the fallback so this
    page still renders when the cluster is down — the count and the sample then
    describe the fallback rather than silently showing zero.
    """
    sample = store.products[:SAMPLE_SIZE]
    try:
        hits, _took, _raw = elastic.run_search(
            store.settings.index,
            {"query": {"match_all": {}}, "_source": ["product_id", elastic.TEXT_FIELD],
             "size": SAMPLE_SIZE},
        )
        sample = []
        for hit in hits:
            source = hit.get("_source", {})
            title, description = elastic.split_text(str(source.get(elastic.TEXT_FIELD, "")))
            sample.append(Product(
                product_id=str(source.get("product_id") or hit.get("_id") or ""),
                title=title,
                description=description,
            ))
    except elastic.SearchError:
        pass

    return DocumentsResponse(
        count=store.indexed_documents(),
        sample=sample,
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
