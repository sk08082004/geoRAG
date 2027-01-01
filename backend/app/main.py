
from contextlib import asynccontextmanager
from urllib.parse import urlsplit, urlunsplit

from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    Response,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from app.api.schemas import AskRequest, SearchRequest
from app.api.settings import Settings, settings
from app.api.routers.system import (
    health as system_health,
    root as system_root,
    router as system_router,
)
from app.api.routers.documents import (
    _document_upload_metadata as _document_upload_metadata,
    _document_file as documents_document_file,
    _upload_response as _upload_response,
    document_detail as documents_document_detail,
    document_pages as documents_document_pages,
    document_version_file as documents_document_version_file,
    documents as documents_list,
    ingestion_status as documents_ingestion_status,
    ingest_document as documents_ingest_document,
    router as documents_router,
    upload_document as documents_upload_document,
)
from app.api.routers.research import (
    _require_document_ready as research_require_document_ready,
    ask_documents as research_ask_documents,
    router as research_router,
    search_documents as research_search_documents,
)
from app.database import get_db
from app.services.documents import (
    MAX_FILE_SIZE,
    DOCUMENTS_DIR,
    DuplicateDocumentError,
    get_document,
)
from app.services.retrieval_service import hybrid_search
from app.services.llm_service import generate_grounded_answer
from app.validation_safety import check_validation_safety
from app.services import ingestion_runtime


# 1. APPLICATION SETTINGS

frontend_url = urlsplit(settings.frontend_origin)
allowed_frontend_origins = [settings.frontend_origin]
if frontend_url.hostname in {"localhost", "127.0.0.1"}:
    local_alias = (
        "127.0.0.1"
        if frontend_url.hostname == "localhost"
        else "localhost"
    )
    alias_netloc = (
        f"{local_alias}:{frontend_url.port}"
        if frontend_url.port
        else local_alias
    )
    allowed_frontend_origins.append(
        urlunsplit((frontend_url.scheme, alias_netloc, "", "", ""))
    )


_ingestion_lock = ingestion_runtime._ingestion_lock
_active_ingestions = ingestion_runtime._active_ingestions
_claim_ingestion = ingestion_runtime._claim_ingestion
_schedule_ingestion = ingestion_runtime._schedule_ingestion
_run_background_ingestion = ingestion_runtime._run_background_ingestion
_reconcile_pending_ingestions = ingestion_runtime._reconcile_pending_ingestions
_latest_ingestion_job = ingestion_runtime._latest_ingestion_job


def _start_ingestion_reconciliation() -> None:
    ingestion_runtime._start_ingestion_reconciliation()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    check_validation_safety()
    _start_ingestion_reconciliation()
    yield


# 3. FASTAPI APPLICATION

app = FastAPI(
    title=settings.app_name,
    description="Backend API for the geoRAG research workspace.",
    version="0.1.0",
    lifespan=lifespan,
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_frontend_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(system_router)
app.include_router(documents_router)
app.include_router(research_router)


def root():
    return system_root()


def health():
    return system_health(settings)


def documents(db: Session = Depends(get_db)):
    return documents_list(db)


def document_detail(document_id: str):
    return documents_document_detail(document_id)


def document_file(
    document_id: str,
    db: Session = Depends(get_db),
):
    return documents_document_file(
        document_id,
        db,
        documents_dir=DOCUMENTS_DIR,
        document_lookup=get_document,
    )


def document_version_file(
    document_id: str,
    version_id: str,
    db: Session = Depends(get_db),
):
    return documents_document_version_file(
        document_id,
        version_id,
        db,
    )


def document_pages(document_id: str):
    return documents_document_pages(document_id)


def _require_document_ready(
    db: Session,
    document_id: str | None,
    version_id: str | None,
) -> None:
    return research_require_document_ready(db, document_id, version_id)


def search_documents(
    request: SearchRequest,
    db: Session = Depends(get_db),
):
    return research_search_documents(request, db)


def ask_documents(
    request: AskRequest,
    db: Session = Depends(get_db),
):
    return research_ask_documents(request, db)


async def upload_document(
    background_tasks: BackgroundTasks,
    response: Response,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    return await documents_upload_document(
        background_tasks,
        response,
        file,
        db,
    )


def ingestion_status(
    job_id: str,
    db: Session = Depends(get_db),
):
    return documents_ingestion_status(job_id, db)


def ingest_document(
    document_id: str,
    db: Session = Depends(get_db),
):
    return documents_ingest_document(document_id, db)


# 5. DOCUMENT ENDPOINTS
