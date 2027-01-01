# geoRAG RAG Speed Test — Complete Data

Audit date: 2026-12-31  
Scope: real geoRAG API, configured PostgreSQL/Qdrant/Cohere/Gemini,
production Next.js frontend, and a second real-document quality evaluation.

This report combines:

1. Initial live performance benchmark.
2. Fresh live performance rerun after manual application restart.
3. Second-document end-to-end RAG quality evaluation.
4. Preliminary local component audit comparison.

No private credentials or private document contents are included.

The metrics in this report document experiments actually conducted against the
real geoRAG application and configured services. This report is an
experimental record, not a fully reproducible benchmark environment.

## 1. Executive Summary

The live tests executed the real geoRAG application. They did not substitute
mocks for live services.

Strongest verified live results:

- Initial live upload + ingestion: 12.3712 s.
- Fresh post-restart upload + ingestion: 13.1587 s.
- Second-document upload + ingestion: 18.4209 s.
- Fresh keyword search p50: 141.733 ms.
- Fresh hybrid retrieval p50: 1.8618 s.
- Fresh `/api/ask` p50: 3.6430 s.
- Fresh direct Gemini generation: 1.5339 s, one run.
- Fresh first visible SSE answer p50: 3.4638 s.
- Fresh stream completion p50: 3.6889 s.
- Second-document `/api/ask` p50: 7.6094 s.
- Second-document first visible SSE answer p50: 7.3797 s.
- Second-document stream completion p50: 7.7850 s.
- Second-document retrieval: relevant chunks rank 1 and 2.
- Second-document faithfulness: 1.00.
- Second-document citation precision/coverage: 1.00.

Cohere was configured and reachable. Initial live attempts and fresh rerun
attempts received HTTP 429 Trial quota errors and correctly fell back to RRF.
The second-document latest search/ask showed successful Cohere reranking
after quota recovery.

## 2. Test Environment

| Item | Value |
|---|---|
| OS | Windows 10 build 10.0.26300 |
| CPU | Intel Core i5-1240P |
| CPU topology | 12 cores / 16 logical processors |
| RAM | 8,245,166,080 bytes |
| Python | 3.11.9 |
| Node.js | v24.16.0 |
| npm | 11.13.0 |
| Next.js | 15.5.28 |
| FastAPI backend | `127.0.0.1:8000` |
| Production frontend | `127.0.0.1:3000` |
| PostgreSQL | Configured and reachable |
| Qdrant | Configured collection reachable |
| Cohere | Configured Trial key, quota-limited during live rerun |
| Gemini | Configured key/model, actual calls passed |

No credentials were printed.

## 3. Preflight

| Service | Initial live | Fresh rerun | Second-document |
|---|---|---|---|
| FastAPI health | PASS | PASS | PASS |
| PostgreSQL SELECT 1 | PASS | PASS | PASS |
| Qdrant collection | PASS | PASS | PASS |
| Cohere configured | PASS | PASS | PASS |
| Cohere live calls | 429 quota | 429 quota | Earlier 429, latest successful |
| Gemini configured | PASS | PASS | PASS |
| Gemini actual calls | PASS | PASS | PASS |
| Production frontend | PASS | PASS | Not separately tested |

## 4. Initial Live Performance Run

### Ingestion

Controlled synthetic PDF:

- 3 pages
- 283 extracted characters
- 1 indexed chunk
- 1 Qdrant point

| Measurement | Result |
|---|---:|
| API upload | 3,829.717 ms |
| Background ingestion completion | 8,541.467 ms |
| Upload + ingestion | 12,371.184 ms |
| End-to-end pages/s | 0.2425 |
| End-to-end chunks/s | 0.0808 |
| Cleanup | PASS |

### Direct component timings

5 runs:

| Component | p50 | p95 | Mean | Max |
|---|---:|---:|---:|---:|
| PDF extraction | 2.917 ms | 4.854 ms | 3.305 ms | 5.204 ms |
| Cleaning | 0.004 ms | 0.006 ms | 0.004 ms | 0.007 ms |
| Chunking | 0.025 ms | 0.041 ms | 0.027 ms | 0.042 ms |
| Metadata | 3.540 ms | 13.482 ms | 5.794 ms | 15.967 ms |
| Embedding | 3.359 ms | 292.990 ms | 75.657 ms | 365.143 ms |

These are tiny synthetic component microbenchmarks, not total ingestion.

### PostgreSQL keyword search

10 runs:

| p50 | p95 | p99 | Mean | Max |
|---:|---:|---:|---:|---:|
| 159.013 ms | 1,730.575 ms | 2,751.476 ms | 444.812 ms | 3,006.702 ms |

### Hybrid retrieval

10 runs:

| p50 | p95 | p99 | Mean | Max |
|---:|---:|---:|---:|---:|
| 1,963.650 ms | 2,186.811 ms | 2,257.931 ms | 1,992.574 ms | 2,275.711 ms |

### Qdrant existing-point upsert

5 runs:

| p50 | p95 | p99 | Mean | Max |
|---:|---:|---:|---:|---:|
| 882.529 ms | 912.920 ms | 913.204 ms | 854.638 ms | 913.275 ms |

This was an upsert of an existing point, not initial insertion.

### Cohere failed live attempts

5 runs:

| p50 | p95 | p99 | Mean | Max |
|---:|---:|---:|---:|---:|
| 678.962 ms | 760.870 ms | 774.379 ms | 676.818 ms | 777.756 ms |

These were HTTP 429 attempts, not successful reranking.

### `/api/ask`

5 runs:

| p50 | p95 | p99 | Mean | Max |
|---:|---:|---:|---:|---:|
| 4,455.561 ms | 5,097.527 ms | 5,106.435 ms | 4,478.995 ms | 5,108.662 ms |

Direct live Gemini generation:

- 2,785.482 ms, one run.

### `/api/ask/stream`

5 runs:

| Metric | p50 | p95 | p99 | Mean | Max |
|---|---:|---:|---:|---:|---:|
| First SSE event | 3,275.934 ms | 4,190.259 ms | 4,367.973 ms | 3,427.770 ms | 4,412.401 ms |
| First answer_delta | 4,813.970 ms | 5,578.268 ms | 5,651.871 ms | 4,738.593 ms | 5,670.272 ms |
| First visible answer | 4,813.970 ms | 5,578.268 ms | 5,651.871 ms | 4,738.593 ms | 5,670.272 ms |
| Done event | 4,958.722 ms | 5,822.582 ms | 5,824.856 ms | 4,948.873 ms | 5,825.425 ms |
| Total stream | 4,959.104 ms | 5,823.035 ms | 5,825.345 ms | 4,949.315 ms | 5,825.922 ms |

### Initial browser run

| Measurement | Result |
|---|---:|
| Page reload/navigation | 2,255 ms |
| Navigation duration | 86.2 ms |
| Response start | 12.5 ms |
| DOM content loaded | 46.5 ms |
| FCP | 84 ms |
| LCP | 84 ms |
| Browser used JS heap | 7,657,288 bytes |
| Suggested-question interaction | 150 ms |
| First visible streaming answer | 8,357 ms |
| Streaming completion | 8,779 ms |

The browser answer was a real citation-validation rejection, not a mock.

## 5. Fresh Live Rerun After Manual Restart

### Ingestion

| Measurement | Result |
|---|---:|
| API upload | 3,791.577 ms |
| Background ingestion completion | 9,367.170 ms |
| Upload + ingestion | 13,158.747 ms |
| End-to-end pages/s | 0.2280 |
| End-to-end chunks/s | 0.0760 |
| Cleanup | PASS |

### Direct component timings

5 runs:

| Component | p50 | p95 | Mean | Max |
|---|---:|---:|---:|---:|
| PDF extraction | 2.612 ms | 3.478 ms | 2.771 ms | 3.483 ms |
| Cleaning | 0.002 ms | 0.003 ms | 0.002 ms | 0.003 ms |
| Chunking | 0.013 ms | 0.019 ms | 0.014 ms | 0.020 ms |
| Metadata | 2.932 ms | 4.541 ms | 3.287 ms | 4.923 ms |
| Embedding | 3.943 ms | 359.599 ms | 92.455 ms | 448.469 ms |

### PostgreSQL keyword search

10 runs:

| p50 | p95 | p99 | Mean | Max |
|---:|---:|---:|---:|---:|
| 141.733 ms | 1,508.034 ms | 2,389.329 ms | 392.425 ms | 2,609.653 ms |

### Hybrid retrieval

10 runs:

| p50 | p95 | p99 | Mean | Max |
|---:|---:|---:|---:|---:|
| 1,861.800 ms | 3,404.258 ms | 4,314.844 ms | 2,114.882 ms | 4,542.491 ms |

### Qdrant existing-point upsert

5 runs:

| p50 | p95 | p99 | Mean | Max |
|---:|---:|---:|---:|---:|
| 761.519 ms | 806.439 ms | 811.685 ms | 761.394 ms | 812.997 ms |

### Cohere failed live attempts

5 runs:

| p50 | p95 | p99 | Mean | Max |
|---:|---:|---:|---:|---:|
| 671.302 ms | 713.845 ms | 715.673 ms | 651.504 ms | 716.130 ms |

### `/api/ask`

5 runs:

| p50 | p95 | p99 | Mean | Max |
|---:|---:|---:|---:|---:|
| 3,643.006 ms | 4,487.561 ms | 4,520.957 ms | 3,830.142 ms | 4,529.307 ms |

Direct live Gemini generation:

- 1,533.852 ms, one run.

### `/api/ask/stream`

5 runs:

| Metric | p50 | p95 | p99 | Mean | Max |
|---|---:|---:|---:|---:|---:|
| First SSE event | 2,809.753 ms | 2,902.087 ms | 2,912.758 ms | 2,834.891 ms | 2,915.426 ms |
| First answer_delta | 3,463.780 ms | 4,391.675 ms | 4,557.450 ms | 3,697.300 ms | 4,598.894 ms |
| First visible answer | 3,463.780 ms | 4,391.675 ms | 4,557.450 ms | 3,697.300 ms | 4,598.894 ms |
| Done event | 3,688.879 ms | 4,590.074 ms | 4,761.523 ms | 3,887.370 ms | 4,804.385 ms |
| Total stream | 3,689.445 ms | 4,590.407 ms | 4,761.861 ms | 3,887.725 ms | 4,804.724 ms |

Answer_delta event counts:

- 3, 4, 3, 3, 3.
- Sources: 1 per run.
- Done: 1 per run.
- Error: 0 per run.

### Fresh browser run

| Measurement | Result |
|---|---:|
| Page reload/navigation | 2,198 ms |
| Navigation duration | 848.6 ms |
| Response start | 193.2 ms |
| DOM content loaded | 311.1 ms |
| FCP | 368 ms |
| LCP | 368 ms |
| Browser used JS heap | 55,245,435 bytes |
| Suggested-question interaction | 175 ms |
| First visible streaming answer | 4,675 ms |
| Streaming completion | 4,921 ms |

The browser answer was a real citation-validation rejection, not a mock.

## 6. Second-Document Quality Evaluation

Source document:

- Existing COCOMO Model M-2.3 PDF
- 11 pages
- 13,080 extracted characters
- 799,507 bytes
- Existing 15 chunks / 15 vectors

Temporary metadata-varied copy:

- 11 pages
- 13,080 extracted characters
- 798,867 bytes
- 15 PostgreSQL chunks
- 15 Qdrant vectors

Question:

> For the hospital management system example, what are the four-year TCOs
> for Make and Buy, the cost savings, the break-even period, and the
> recommendation?

Expected answer:

- Make TCO: ₹14,80,000
- Buy TCO: ₹13,20,000
- Cost savings: ₹1,60,000
- Break-even: 6.67 years
- Recommendation: Buy, saving ₹1,60,000 over four years and taking six
  months less to implement, assuming requirements are met.

### Ingestion

| Measurement | Result |
|---|---:|
| API upload | 5,518.002 ms |
| Background ingestion completion | 12,902.883 ms |
| Upload + ingestion | 18,420.886 ms |
| End-to-end pages/s | 0.5972 |
| End-to-end chunks/s | 0.8143 |
| PostgreSQL chunks | 15 |
| Qdrant vectors | 15 |
| Cleanup | PASS |

### Retrieval quality

Actual `/api/search` limit=10 returned 10 chunks.

Relevant chunks:

- Chunk 14, pages 10–11: rank 1.
- Chunk 13, pages 9–10: rank 2.

Ranks 3–10 were irrelevant.

| Metric | Result |
|---|---:|
| Precision@5 | 0.40 |
| Recall@5 | 1.00 |
| Precision@10 | 0.20 |
| Recall@10 | 1.00 |
| MRR | 1.00 |
| nDCG@10 | 1.00 |

Relevant passage recovery was strong. Top-5/top-10 precision was weak.

### Answer faithfulness

Actual answer:

- Make TCO ₹14,80,000
- Buy TCO ₹13,20,000
- Cost savings ₹1,60,000
- Break-even 6.67 years
- Recommendation Buy
- Six months less to implement
- Assuming requirements are met

Faithfulness: **1.00 / 1.00**.

Every important claim matched pages 10–11. No unsupported fact or
hallucination was observed.

### Citation reliability

- [S1] appeared 5 times.
- [S1] mapped to chunk 14, pages 10–11.
- [S1] reranker score: 0.82177.
- Valid citations: 1.
- Invalid citations: 0.
- Citation precision: 1.00.
- Citation coverage: 1.00.

The source chunk supported every important claim.

### Response performance

`/api/ask`, 5 runs:

| p50 | p95 | Mean | Max |
|---:|---:|---:|---:|
| 7,609.443 ms | 8,032.074 ms | 7,204.307 ms | 8,049.624 ms |

Direct hybrid, 10 runs:

| p50 | p95 | Mean | Max |
|---:|---:|---:|---:|
| 2,773.578 ms | 3,676.197 ms | 2,938.367 ms | 4,082.111 ms |

`/api/search`, 10 runs:

| p50 | p95 | Mean | Max |
|---:|---:|---:|---:|
| 3,634.637 ms | 3,895.362 ms | 3,661.406 ms | 3,935.665 ms |

Streaming, 5 runs:

| Metric | p50 | p95 | Mean | Max |
|---|---:|---:|---:|---:|
| First SSE event | 4,009.692 ms | 5,413.317 ms | 4,235.078 ms | 5,691.116 ms |
| First answer_delta | 7,379.748 ms | 9,687.938 ms | 7,372.087 ms | 10,083.540 ms |
| First visible answer | 7,379.748 ms | 9,687.938 ms | 7,372.087 ms | 10,083.540 ms |
| Done event | 7,784.980 ms | 10,380.388 ms | 7,912.367 ms | 10,828.210 ms |
| Total stream | 7,785.608 ms | 10,381.244 ms | 7,913.016 ms | 10,829.091 ms |

No stream failures occurred.

### Cohere behavior

Earlier rerank attempts received HTTP 429 and the application fell back to RRF.

Latest actual search/ask:

- `reranker_provider=cohere`
- Rank 1 score 0.82177
- Rank 2 score 0.58067614
- S1 score 0.82177

Successful Cohere reranking occurred after quota recovery.

Successful reranking-only latency remains BLOCKED.

## 7. Comparison

| Metric | Initial live | Fresh rerun | Second-document |
|---|---:|---:|---:|
| Upload | 3.8297 s | 3.7916 s | 5.5180 s |
| Ingestion completion | 8.5415 s | 9.3672 s | 12.9029 s |
| Upload + ingestion | 12.3712 s | 13.1587 s | 18.4209 s |
| Keyword p50 | 159.013 ms | 141.733 ms | Not measured |
| Hybrid p50 | 1.9637 s | 1.8618 s | 2.7736 s |
| `/api/search` p50 | Not measured | Not measured | 3.6346 s |
| `/api/ask` p50 | 4.4556 s | 3.6430 s | 7.6094 s |
| Direct Gemini | 2.7855 s | 1.5339 s | Not measured |
| First visible stream p50 | 4.8140 s | 3.4638 s | 7.3797 s |
| Stream completion p50 | 4.9587 s | 3.6889 s | 7.7850 s |
| Retrieval quality | Not established | Not established | Precision@5 .40, Recall@5 1.00 |
| Answer faithfulness | Not established | Not established | 1.00 |
| Citation reliability | Not established | Not established | 1.00 |

The runs are not directly comparable because:

- Document sizes differ.
- Chunk counts differ.
- Questions differ.
- Cohere quota behavior differs.
- Workload and machine/service conditions differ.
- Sample counts differ.
- The second-document latest search had successful Cohere reranking.

## 8. Preliminary Local Audit Comparison

The December 31 preliminary local audit established:

- Synthetic PDF extraction 31.384 ms median.
- Embedding 703.813 ms median for 32 texts.
- Health 12.340 ms median.
- Frontend build 44.188 s.
- Production server readiness 3.2 s.
- Production page response 137.671 ms, one request.

These are component/build measurements, not live end-to-end ingestion.

The live 0.2280–0.5972 pages/s end-to-end numbers include API, database,
Qdrant, process, background scheduling and network overhead.

## 9. BLOCKED and unavailable measurements

- Exact extraction-only duration.
- Exact cleaning-only duration.
- Exact chunking-only duration.
- Exact metadata-only duration.
- Exact embedding-only duration.
- Exact PostgreSQL persistence duration.
- Initial Qdrant insertion duration.
- Semantic-only retrieval latency.
- RRF fusion-only latency.
- Successful Cohere reranking-only latency.
- `/api/ask` retrieval/reranking decomposition.
- Gemini token count/tokens per second.
- Reliable SSE token count/tokens per second.
- Provider-vs-backend streaming decomposition.
- Browser repeated distribution/Lighthouse.

## 10. Reliability and limitations

- 10-sample p95/p99 distributions are preliminary.
- 5-sample ask/stream distributions are preliminary.
- Direct Gemini generation was one run.
- Cohere successful reranking was quota-dependent.
- Initial live and fresh rerun used a 3-page synthetic PDF.
- Second-document evaluation used one 11-page document and one question.
- Retrieval quality metrics are one-question manual qrels.
- Faithfulness/citation scores are one-answer claim-by-claim evaluations.
- No uncontrolled concurrent load test was performed.
- No private document contents or credentials are included.
- No private PDF-derived data is included.

## 11. Cleanup verification

Initial live synthetic document:

- Current document HTTP 404.
- Current Qdrant points 0.

Fresh rerun synthetic document:

- Current document HTTP 404.
- Current Qdrant points 0.
- Cleanup response current document ID correct.

Second-document temporary copy:

- DELETE HTTP 200.
- Document GET HTTP 404.
- Qdrant points 0.
- Existing COCOMO source document remained HTTP 200.
- Existing COCOMO chunks 15.
- Existing COCOMO vectors 15.

No existing documents were deleted or modified.

## 12. Overall assessment

The live tests established credible real application timing evidence.

The second-document evaluation established:

- Strong recall.
- Relevant chunks rank 1 and 2.
- Weak top-5/top-10 precision.
- Perfect one-answer faithfulness.
- Perfect one-answer citation precision/coverage.

The strongest performance improvement opportunity is reducing:

- Hybrid retrieval latency.
- `/api/ask` latency.
- First visible SSE answer latency.
- Irrelevant retrieval candidates.

Exact ingestion-stage timing and successful Cohere reranking-only latency
remain the most important missing measurements.
