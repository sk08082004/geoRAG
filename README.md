# geoRAG

<p align="center">
  <strong>Grounded AI research across your document collections.</strong>
</p>

<p align="center">
  A document-based research workspace that combines hybrid retrieval and generative AI to help users explore PDF collections and obtain answers with verifiable document and page citations.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/Next.js-15-000000?logo=nextdotjs&logoColor=white" alt="Next.js 15" />
  <img src="https://img.shields.io/badge/TypeScript-5.7-3178C6?logo=typescript&logoColor=white" alt="TypeScript" />
  <img src="https://img.shields.io/badge/PostgreSQL-Supabase-3ECF8E?logo=supabase&logoColor=white" alt="Supabase PostgreSQL" />
  <img src="https://img.shields.io/badge/Qdrant-Vector%20Search-DC382D?logo=qdrant&logoColor=white" alt="Qdrant" />
  <img src="https://img.shields.io/badge/Gemini-Grounded%20Answers-4285F4?logo=google&logoColor=white" alt="Google Gemini" />
</p>


---

## Overview

geoRAG is a document-based research and question-answering application for PDF collections. It supports upload, document versioning, page-aware extraction, semantic and keyword retrieval, optional reranking, and grounded answer generation.

The application is intended for local or self-hosted research workflows. It does not currently provide authentication, multi-user isolation, distributed ingestion, or a production deployment configuration.

### Explore the Workspace

#### 1. Document Library

The document index shows the available PDF library, document status, page count, file size, and preview/navigation controls.

<p align="center">
  <img src="others/benchmarking_V1.0/public_screenshots/index_safe.png" alt="geoRAG document library and index" width="100%" />
</p>

#### 2. PDF Viewer

The PDF workspace opens a selected document, displays its current page, and provides page navigation and document context.

<p align="center">
  <img src="others/benchmarking_V1.0/public_screenshots/pdf-viewer_safe.png" alt="geoRAG PDF viewer and page navigation" width="100%" />
</p>

#### 3. AI Research and Citations

The research panel shows a real focused-document question, a completed Gemini answer, citation markers, and source evidence controls.

<p align="center">
  <img src="others/benchmarking_V1.0/public_screenshots/research_safe.png" alt="geoRAG AI research response with citations" width="100%" />
</p>

## Why geoRAG?

- **Hybrid retrieval:** combines Qdrant semantic search with PostgreSQL keyword search.
- **RRF fusion:** merges semantic and keyword rankings without relying on one retrieval method.
- **Optional Cohere reranking:** improves candidate ordering when configured; RRF fallback remains available.
- **Verified evidence:** database provenance checks exclude mismatched document/version/chunk results.
- **Document/version-aware research:** focused questions can target one document and version.
- **Integrated PDF navigation:** citations link to the exact document version and PDF page.
- **Gemini answer generation:** answers are generated from verified evidence passages.

Combining these features keeps research answers tied to source documents instead of relying only on a generic LLM response.

## How it works

<p align="center">
  <img src="frontend/public/georag-architecture.svg" alt="geoRAG architecture and workflow" width="100%" />
</p>

PostgreSQL stores document metadata, versions, page text, chunks, ingestion jobs, and provenance. Qdrant stores chunk vectors. The application combines PostgreSQL keyword retrieval with Qdrant semantic retrieval, applies RRF, optionally reranks with Cohere, validates citation provenance, then sends verified evidence to Gemini.

## Technology stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 15, React 19, TypeScript |
| Backend | Python 3.10+, FastAPI, Pydantic |
| Database | PostgreSQL / Supabase PostgreSQL, SQLAlchemy |
| Vector database | Qdrant REST API |
| Embeddings | FastEmbed |
| Retrieval | Hybrid semantic + keyword search, RRF |
| Reranking | Cohere Rerank API, optional |
| Answer generation | Google Gemini through `google-genai` |
| PDF processing | `pypdf`, PDF.js through `pdfjs-dist` |

## Performance & Efficiency

The canonical current RAG speed and quality report is:

[RAG_SPEED_TEST_COMPLETE.md](others/benchmarking_V1.0/RAG_SPEED_TEST_COMPLETE.md)

The historical retrieval and RAG evaluation reference is:

[BENCHMARK_RESULTS.md](others/benchmarking_V1.0/BENCHMARK_RESULTS.md)

The report contains the initial live benchmark, fresh post-restart live
benchmark, second-document quality evaluation, browser measurements,
limitations, comparisons and cleanup verification.

The report is one-machine, one-environment evidence. It does not claim
universal RAG accuracy or production readiness.

The historical benchmark archive is intentionally not included in this public
release. Its absence does not invalidate the reported experimental results,
and this repository does not provide a fully reproducible historical benchmark
environment.

## Project structure

```text
geoRAG/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   ├── schemas.py
│   │   │   ├── settings.py
│   │   │   └── routers/
│   │   ├── services/
│   │   ├── database.py
│   │   ├── environment.py
│   │   ├── main.py
│   │   ├── models.py
│   │   └── validation_safety.py
│   ├── migrations/
│   ├── scripts/
│   ├── tests/
│   ├── alembic.ini
│   ├── pytest.ini
│   ├── requirements-dev.txt
│   └── requirements.txt
├── frontend/
│   ├── app/
│   ├── public/
│   ├── tests/
│   ├── package.json
│   └── package-lock.json
├── others/
│   └── benchmarking_V1.0/
│       ├── BENCHMARK_RESULTS.md
│       ├── RAG_SPEED_TEST_COMPLETE.md
│       ├── img/
│       └── public_screenshots/
├── LICENSE
├── README.md
└── .gitignore
```

Private development-only datasets, source documents, local logs, local environment files, generated files, caches, and local-only material are excluded from the public repository. The public benchmark reports, benchmark graphs, and safe screenshots under `others/benchmarking_V1.0/` are intentionally included.

## Getting Started

### Prerequisites

- Git
- Python 3.10 or newer
- Node.js 20.16 or newer
- npm
- PostgreSQL or Supabase PostgreSQL
- Qdrant Cloud or a configured Qdrant REST instance
- Gemini API credentials for grounded answer generation
- Cohere API credentials only when reranking is enabled

### Backend

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Configure `backend/.env`:

- `APP_NAME`
- `APP_ENV`
- `ENV_FILE` process-level selector; default `backend/.env`
- `DATABASE_URL`
- `QDRANT_URL`
- `QDRANT_API_KEY` when required
- `QDRANT_COLLECTION_NAME`
- `QDRANT_TIMEOUT_SECONDS`
- `GEMINI_API_KEY`
- `GEMINI_MODEL`
- `GEMINI_TIMEOUT_MS`
- `COHERE_API_KEY` optional
- `DOCUMENTS_DIR` optional; defaults to `others/backend/data/documents`
- `FRONTEND_ORIGIN`
- `EVIDENCE_RELEVANCE_SHADOW_THRESHOLD`
- `GEORAG_VALIDATION_MODE`

Start:

```powershell
python -m uvicorn app.main:app --reload
```

### Frontend

```powershell
cd frontend
npm install
Copy-Item .env.example .env.local
npm run dev
```

The frontend uses:

```text
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000
```

### Local URLs

- Frontend: `http://localhost:3000`
- Backend: `http://127.0.0.1:8000`
- Swagger: `http://127.0.0.1:8000/docs`
- Health: `http://127.0.0.1:8000/api/health`

## Database setup

geoRAG uses **PostgreSQL** (or Supabase PostgreSQL) to store document metadata, versions, extracted pages, text chunks, and ingestion records.

The database schema must be provisioned before starting the application. FastAPI does not automatically create tables or execute database migrations.

### Database migrations

The repository includes an Alembic migration history for upgrading the original prototype database to the versioned document schema:

| Revision | Description |
|---|---|
| `5db5f5bb5056` | Baseline revision for the existing prototype schema |
| `dde87948a428` | Converts the prototype schema to the versioned knowledge-base schema |

These migrations are intended for databases that already have the expected prototype tables and structure. They are **not a fresh-database initialization process**.

### Setting up a new database

A complete blank-database schema bootstrap is not included in the current migration history. Before running geoRAG against a new PostgreSQL database, provision a schema that matches the application's SQLAlchemy models.

### Upgrading an existing database

Before applying migrations, verify that the database matches the expected prototype schema and migration prerequisites. Back up the database before performing schema changes.

Once the prerequisites are confirmed, the migration can be applied using:

```text
alembic upgrade head
```

Do not run this command against an empty database or an existing versioned database without first verifying its schema and Alembic revision state.

## API documentation

When the backend is running, Swagger is available at:

```text
http://127.0.0.1:8000/docs
```

The current API includes system, document, ingestion, search, and grounded-answer endpoints.

## License

This public-release workspace uses the MIT License.

See [LICENSE](LICENSE).
