# geoRAG Benchmark Results

Historical benchmark reference for the completed retrieval and RAG evaluations
preserved under `benchmark_archive/`. This document reports saved results only;
it does not authorize or perform benchmark execution.

The metrics and conclusions below document experiments actually conducted during
development. They are historical experimental evidence, not hypothetical
projections or claims that the public release can rerun the same work.

## Public-release availability notice

The public-release workspace intentionally does not include the historical
`benchmark_archive/` directory or its datasets, scripts, JSONL/CSV/XLSX
outputs, model predictions, logs, reports, or private benchmark artifacts.
The `benchmark_archive/...` paths below are historical references to the
original private repository. They are preserved for traceability but do not
resolve in this public-release workspace.

The canonical current live RAG speed and quality report is:

[RAG_SPEED_TEST_COMPLETE.md](RAG_SPEED_TEST_COMPLETE.md)

The historical report below remains useful for the saved BEIR, MTEB, and
RAGAS result numbers, but it cannot be independently reproduced from this
public-release workspace without the omitted historical archive.

The omission of that archive does not invalidate the reported results. It means
the public release cannot independently reconstruct or rerun the historical
experiments; the reported scores still record experiments that were actually
conducted.

## 1. Project and Benchmark Overview

This reference covers the completed evaluations requested for geoRAG:

- BEIR retrieval on SciFact and NFCorpus.
- MTEB retrieval on five individual tasks.
- RAGAS evaluation on 30 FIQA examples.

The archive also preserves scripts, datasets, environments, reports, partial
experiments, diagnostics, and other historical material. Those items have not
been promoted to completed benchmark results here. All paths in this document
are relative to the repository root unless identified as relative links.

## 2. Executive Summary

- The best completed SciFact retrieval configuration was Hybrid RRF followed
  by Cohere `rerank-v5.0-fast`: nDCG@10 **0.9151911826384839** over 188
  evidence-judged claims. All 300 requests completed, but only 188 claims had
  positive evidence qrels and contributed to the macro metrics.
- The best NFCorpus retrieval configuration was Hybrid RRF followed by Cohere
  `rerank-v5.0-fast`: nDCG@10 **0.3970957552314582** over 323 judged queries.
- The completed MTEB run used one semantic embedding configuration on all five
  test tasks. SciFact had the highest task nDCG@10 (**0.64508**) and SCIDOCS
  the lowest (**0.21641**); these are task-specific results, not an aggregate.
- RAGAS FIQA completed 30 generated answers and all 150 metric slots. Mean
  faithfulness was **0.9408333333333334** and mean context recall was
  **0.7189694564694565**.
- These results suggest that hybrid retrieval and reranking improved top-10
  retrieval on both custom BEIR datasets, while retrieval quality varies by
  dataset. The small RAGAS evaluation reports quality dimensions for its saved
  answers and contexts, not a general correctness guarantee.
- Scores from BEIR, MTEB, and RAGAS use different datasets and protocols. They
  are not combined into a single score and do not establish defence-domain
  performance or enterprise production readiness.

## 3. Benchmark Inventory and Completion Status

| Family | Evaluation | Status included here | Completed scope |
|---|---|---|---|
| BEIR | SciFact | Completed | Semantic, keyword, Hybrid RRF, and a separate complete Hybrid RRF + Cohere run; metric denominator is 188 judged claims. |
| BEIR | NFCorpus | Completed | Semantic, keyword, Hybrid RRF, and Hybrid RRF + Cohere on 323 judged queries. |
| MTEB Retrieval | ArguAna | Completed | Test split; loaded from the saved MTEB cache during the final five-task run. |
| MTEB Retrieval | FiQA2018 | Completed | Test split. |
| MTEB Retrieval | NFCorpus | Completed | Test split. |
| MTEB Retrieval | SciFact | Completed | Test split. |
| MTEB Retrieval | SCIDOCS | Completed | Test split. |
| RAGAS | FIQA | Completed | 30 answers; 150/150 metric slots successful after a failed-slot-only recovery. |

This list excludes the incomplete/mixed SciFact Cohere attempt, RGB tracks,
defence-specific evaluation, incomplete experiments, and smoke tests. Their
files remain in the archive and are not represented as completed results.
Older archive-level inventory and master reports are historical snapshots;
where their FIQA counts differ, the final FIQA report and the final machine
outputs cited below are authoritative for this document.

## 4. BEIR Evaluation

The BEIR experiments used isolated benchmark implementations and saved
rankings/metrics. They did not query the production geoRAG database or Qdrant.
The evaluation cutoff was 10. SciFact and NFCorpus use their dataset-specific
qrels and metric handling described below.

### SciFact

**Dataset.** SciFact is a scientific claim-evidence retrieval dataset: a
claim is the query and relevant scientific abstracts are evidence documents.
The benchmark used the official AllenAI SciFact `claims_dev.jsonl` evidence
keys.

| Dataset item | Count |
|---|---:|
| Corpus documents | 5,183 |
| Test claims / queries | 300 |
| Binary evidence relevance judgments | 209 |
| Claims with at least one relevant evidence document | 188 |
| Claims with no evidence document | 112 |

The report macro-averages metrics over the 188 claims with positive
evidence-derived qrels; the 112 claims without a positive evidence judgment
are excluded. Missing retrieved documents contribute no relevance. Relevance
is binary for these SciFact metrics, and the cutoff is 10.

**Retrieval configurations tested.**

- **Semantic:** FastEmbed `sentence-transformers/all-MiniLM-L6-v2`, 384
  dimensions, cosine similarity.
- **Keyword:** isolated BM25 approximation with English stopword removal and
  basic suffix stemming; it is not PostgreSQL English full-text search.
- **Hybrid RRF:** semantic top 30 and keyword top 30 fused with reciprocal rank
  fusion, `k=60`; evaluate the final top 10.
- **Hybrid RRF + Cohere:** rerank 30 fused candidates with
  `rerank-v5.0-fast`; the reported result below is the distinct complete run,
  with 300/300 query requests successful.

**Results.** Values below retain the precision in the authoritative
`metrics.json` files.

| Configuration | nDCG@10 | MAP@10 | Recall@10 | Precision@10 | MRR@10 | Evaluation status |
|---|---:|---:|---:|---:|---:|---|
| Semantic | 0.7742752652288645 | 0.726660756501182 | 0.9117021276595745 | 0.09999999999999999 | 0.7313724248564676 | Completed; 188 judged queries |
| Keyword | 0.8222931704543777 | 0.7847323539344817 | 0.925 | 0.1 | 0.7946555217831816 | Completed; 188 judged queries |
| Hybrid RRF | 0.8340248134050279 | 0.7930175616345831 | 0.9436170212765957 | 0.10265957446808514 | 0.8047787909490037 | Completed; 188 judged queries |
| Hybrid RRF + Cohere (complete run) | 0.9151911826384839 | 0.8951462765957446 | 0.9675531914893617 | 0.10638297872340433 | 0.9015070921985816 | Completed; 300/300 requests, 188 judged queries scored |

**Best configuration and observations.** Hybrid RRF + Cohere was best on each
reported metric among the completed SciFact configurations. Its nDCG@10 is
0.0811663692334562 higher than the Hybrid RRF score under this protocol.
Keyword retrieval also exceeded semantic-only retrieval on all five listed
metrics, and RRF improved on keyword retrieval. These are dataset-specific
comparisons, not a claim about all geoRAG traffic.

A separate mixed Cohere attempt in `scifact_baseline_v1` had 160 successful
rerankings and 140 RRF fallbacks. It is intentionally excluded from the result
tables because it was not a complete evaluation. Its presence does not change
the complete run's scores.

**Authoritative artifacts:**

- `benchmark_archive/beir/reports/SCIFACT_BASELINE_REPORT.md`
- `benchmark_archive/beir/reports/SCIFACT_COHERE_COMPLETE_REPORT.md`
- `benchmark_archive/beir/results/scifact_baseline_v1/metrics.json`
- `benchmark_archive/beir/results/scifact_cohere_complete_v1/metrics.json`
- `benchmark_archive/beir/results/scifact_cohere_complete_v1/run_metadata.json`
- `benchmark_archive/beir/results/scifact_cohere_complete_v1/run_state.json`

### NFCorpus

**Dataset.** NFCorpus is a medical and health information retrieval dataset
with judged queries and article/document candidates. The experiment used the
official NFCorpus test qrels.

| Dataset item | Count |
|---|---:|
| Corpus documents | 3,633 |
| Judged queries | 323 |
| Relevance judgments | 12,334 |
| Mean judged relevant documents per query | 38.18575851393189 |

The evaluation used cutoff 10. nDCG@10 uses graded relevance and exponential
gain (`2^grade - 1`); MAP@10, Recall@10, Precision@10, and MRR@10 treat any
positive qrel grade as relevant. MAP and Recall use all judged relevant
documents as the query denominator; Precision divides by 10.

**Retrieval configurations.** Semantic retrieval used
`sentence-transformers/all-MiniLM-L6-v2` through FastEmbed 0.9.1 (384
dimensions). Keyword retrieval used the isolated BM25 approximation. Hybrid
RRF fused semantic and keyword top-30 lists with `k=60`, retaining 30
candidates. Cohere `rerank-v5.0-fast` reranked the fused candidates. All
configurations used the same 323 queries and qrels.

**Results.** Values below retain the precision in
`nfcorpus_baseline_v1/metrics.json`.

| Configuration | nDCG@10 | MAP@10 | Recall@10 | Precision@10 | MRR@10 | Evaluation status |
|---|---:|---:|---:|---:|---:|---|
| Semantic | 0.3172715136675965 | 0.11082911029858558 | 0.15498797328057842 | 0.24334365325077403 | 0.5076539387684896 | Completed; 323 judged queries |
| Keyword | 0.3263098872786698 | 0.12076939064301269 | 0.15585410156593105 | 0.2337461300309598 | 0.5297963044867069 | Completed; 323 judged queries |
| Hybrid RRF | 0.3526772297055555 | 0.1339477932365179 | 0.1734193399901654 | 0.2557275541795666 | 0.5600606909430438 | Completed; 323 judged queries |
| Hybrid RRF + Cohere | 0.3970957552314582 | 0.15363982569153126 | 0.1907565887435349 | 0.286687306501548 | 0.607544596786083 | Completed; Cohere 323/323 successful |

**Best configuration and observations.** Hybrid RRF + Cohere had the highest
score for each reported metric. Its nDCG@10 exceeded Hybrid RRF by
0.0444185255259027. Hybrid RRF outperformed either semantic or keyword
retrieval alone on all five listed measures. The absolute scores are specific
to NFCorpus, its qrels, and this isolated implementation.

**Authoritative artifacts:**

- `benchmark_archive/beir/reports/NFCORPUS_BASELINE_REPORT.md`
- `benchmark_archive/beir/results/nfcorpus_baseline_v1/metrics.json`
- `benchmark_archive/beir/results/nfcorpus_baseline_v1/run_metadata.json`
- `benchmark_archive/beir/results/nfcorpus_baseline_v1/run_state.json`
- `benchmark_archive/beir/results/nfcorpus_baseline_v1/README.md`

## 5. MTEB Retrieval Evaluation

The completed run used MTEB 2.27.25 with FastEmbed 0.9.1 and the pinned
`sentence-transformers/all-MiniLM-L6-v2` ONNX artifact. It used 384 dimensions,
batch size 32, corpus chunks of 5,000, no query/document prefixes, cosine
similarity, and the `test` split. The ONNX artifact revision is
`d13954661f83248295ba75c1ed411eef3b7b936e` (SHA-256
`BBD7B466F6D58E646FDC2BD5FD67B2F5E93C0B687011BD4548C420F7BD46F0C5`).

The results report the five official retrieval measures at cutoff 10:
nDCG@10, MAP@10, Recall@10, P@10, and MRR@10. No cross-task aggregate score
was computed or reported. The native MTEB output also preserves additional
cutoffs and diagnostic fields; the task-level tables below use the five
@10 measures consistently reported in the run report.

| Task | Dataset and test-set information | Task description |
|---|---|---|
| ArguAna | `mteb/arguana`, revision `c22ab2a51041ffd869aaddef7af8d8215647e41a`; 8,674 documents, 1,406 test queries and 1,406 test qrels; test split | Retrieval of arguments relevant to an argument/query; the task metadata lists social, web, and written domains. |
| FiQA2018 | `mteb/fiqa`, revision `27a168819829fe9bcd655c2df245fb19452e8e06`; 57,638 documents, 6,648 test queries and 648 test qrels; test split | Financial question-answer retrieval; the task metadata lists written and financial domains. 38 corpus texts were empty and were retained by the adapter. |
| NFCorpus | `mteb/nfcorpus`, revision `ec0fa4fe99da2ff19ca1214b7966684033a58814`; 3,633 documents, 3,237 test queries and 323 test qrels; test split | Medical/academic information retrieval. The loaded query pool is larger than the subset with qrels. |
| SciFact | `mteb/scifact`, revision `d56462d0e63a25450459c4f213e49ffdb866f7f9`; 5,183 documents, 1,109 test queries and 300 test qrels; test split | Retrieval of scientific evidence for claims; task metadata lists academic, medical, and written domains. |
| SCIDOCS | `mteb/scidocs`, revision `f8c2fcf00f625baaa80f62ec5bd9e1fff3b8ae88`; 25,657 documents, 1,000 test queries and 1,000 test qrels; test split | Scientific-document retrieval; task metadata lists academic, written, and non-fiction domains. 344 corpus texts were empty and were retained by the adapter. |

**Individual task results.** These are the saved native MTEB values, not
rounded estimates.

| Task | nDCG@10 | MAP@10 | Recall@10 | P@10 | MRR@10 | Status |
|---|---:|---:|---:|---:|---:|---|
| ArguAna | 0.50172 | 0.41171 | 0.7909 | 0.07909 | 0.411713 | Completed |
| FiQA2018 | 0.36867 | 0.29141 | 0.44131 | 0.10448 | 0.4451223544973544 | Completed |
| NFCorpus | 0.31594 | 0.11048 | 0.15499 | 0.24334 | 0.5040419676642587 | Completed |
| SciFact | 0.64508 | 0.59593 | 0.78333 | 0.08833 | 0.6047248677248677 | Completed |
| SCIDOCS | 0.21641 | 0.12938 | 0.23087 | 0.114 | 0.35941984126984083 | Completed |

Only this semantic embedding configuration is represented in the completed
five-task run; there is no within-MTEB model/configuration comparison from
which to claim a comparative “best.” Scores differ substantially across
tasks. SciFact is the highest nDCG@10 task in this run and SCIDOCS is the
lowest, but task datasets, query distributions, and relevance judgments are
not interchangeable.

**Authoritative artifacts:**

- `benchmark_archive/mteb/reports/MTEB_RETRIEVAL_RESULTS.md`
- `benchmark_archive/mteb/config.json`
- `benchmark_archive/mteb/results/run_20261127T184940Z/native_mteb_results.json`
- `benchmark_archive/mteb/results/run_20261127T184940Z/run_config.json`
- `benchmark_archive/mteb/results/run_20261127T184940Z/run_state.json`
- `benchmark_archive/mteb/results/run_20261127T184940Z/environment.json`
- `benchmark_archive/mteb/results/run_20261127T184940Z/run.log`
- Task predictions are in `benchmark_archive/mteb/results/run_20261127T184940Z/predictions/`.

## 6. RAGAS Evaluation

**Dataset and run.** FIQA used the pinned `vibrantlabsai/fiqa` dataset,
`ragas_eval_v3` configuration, baseline split, and 30 saved examples. The
dataset revision is `ec747e0a5aa49ab02f997236c9fd069cf51cc6dc`. The saved run
generated 30/30 answers with `gemini-3.5-flash-lite` at temperature 0.2.
RAGAS 0.4.4 evaluated faithfulness, answer relevancy, context precision,
context recall, and the supplementary no-reference context-utilization
metric. The judge model was also `gemini-3.5-flash-lite`; answer relevancy
used `sentence-transformers/all-MiniLM-L6-v2` through FastEmbed.

| Metric | Mean score | Successful evaluations | Failed | Pending / unknown |
|---|---:|---:|---:|---:|
| Faithfulness | 0.9408333333333334 | 30/30 | 0 | 0 |
| Answer relevancy | 0.7652510451595993 | 30/30 | 0 | 0 |
| Context precision | 0.7666666665899996 | 30/30 | 0 | 0 |
| Context recall | 0.7189694564694565 | 30/30 | 0 | 0 |
| Context utilization | 0.8999999999099993 | 30/30 | 0 | 0 |
| **Total metric slots** | — | **150/150** | **0** | **0** |

The final failed-slot recovery preserved all 136 previously successful scores
and recovered 14 previously failed metric slots. It used an effective
12-second request-start pacing interval and a 2,048 output-token limit.
Generation was not rerun. The frozen run metadata still records the original
7-second pacing and 1,024-token settings; the effective retry override is
recorded separately in `execution_metadata.json`. The recovery report records
24 successful judge HTTP requests for that retry, with no 429 or incomplete
output failures. Those are historical run details, not requests made while
preparing this archive and document.

Faithfulness and context utilization means are high in this 30-example
sample. Context recall is lower, suggesting that relevant reference-answer
content was not always represented in the supplied contexts. These metrics
do not independently prove answer correctness or retrieval quality beyond
this dataset, sample, and judge setup.

**Authoritative artifacts:**

- `benchmark_archive/ragas/reports/RAGAS_FIQA_FINAL_RESULTS.md`
- `benchmark_archive/ragas/runs/fiqa_fresh_v1/run_metadata.json`
- `benchmark_archive/ragas/runs/fiqa_fresh_v1/execution_metadata.json`
- `benchmark_archive/ragas/runs/fiqa_fresh_v1/metrics.json`
- `benchmark_archive/ragas/runs/fiqa_fresh_v1/metric_scores.jsonl`
- `benchmark_archive/ragas/runs/fiqa_fresh_v1/generation_outputs.jsonl`
- `benchmark_archive/ragas/runs/fiqa_fresh_v1/evaluation_samples.jsonl`

## 7. Consolidated Benchmark Results Table

Scores in this summary table are rounded to six decimal places where useful.
The detailed sections above retain the precision in the source files. Each
row is a metric from a completed configuration/task; no unrelated metrics
are averaged together.

| Benchmark family | Dataset / task | Evaluation metric | Final score | Evaluation status | Best-performing configuration |
|---|---|---|---:|---|---|
| BEIR | SciFact — Semantic | nDCG@10 | 0.774275 | Completed; 188 judged queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Semantic | MAP@10 | 0.726661 | Completed; 188 judged queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Semantic | Recall@10 | 0.911702 | Completed; 188 judged queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Semantic | Precision@10 | 0.100000 | Completed; 188 judged queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Semantic | MRR@10 | 0.731372 | Completed; 188 judged queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Keyword | nDCG@10 | 0.822293 | Completed; 188 judged queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Keyword | MAP@10 | 0.784732 | Completed; 188 judged queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Keyword | Recall@10 | 0.925000 | Completed; 188 judged queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Keyword | Precision@10 | 0.100000 | Completed; 188 judged queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Keyword | MRR@10 | 0.794656 | Completed; 188 judged queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Hybrid RRF | nDCG@10 | 0.834025 | Completed; 188 judged queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Hybrid RRF | MAP@10 | 0.793018 | Completed; 188 judged queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Hybrid RRF | Recall@10 | 0.943617 | Completed; 188 judged queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Hybrid RRF | Precision@10 | 0.102660 | Completed; 188 judged queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Hybrid RRF | MRR@10 | 0.804779 | Completed; 188 judged queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Hybrid RRF + Cohere (complete) | nDCG@10 | 0.915191 | Completed; 300/300 requests, 188 scored queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Hybrid RRF + Cohere (complete) | MAP@10 | 0.895146 | Completed; 300/300 requests, 188 scored queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Hybrid RRF + Cohere (complete) | Recall@10 | 0.967553 | Completed; 300/300 requests, 188 scored queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Hybrid RRF + Cohere (complete) | Precision@10 | 0.106383 | Completed; 300/300 requests, 188 scored queries | Hybrid RRF + Cohere (complete run) |
| BEIR | SciFact — Hybrid RRF + Cohere (complete) | MRR@10 | 0.901507 | Completed; 300/300 requests, 188 scored queries | Hybrid RRF + Cohere (complete run) |
| BEIR | NFCorpus — Semantic | nDCG@10 | 0.317272 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Semantic | MAP@10 | 0.110829 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Semantic | Recall@10 | 0.154988 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Semantic | Precision@10 | 0.243344 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Semantic | MRR@10 | 0.507654 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Keyword | nDCG@10 | 0.326310 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Keyword | MAP@10 | 0.120769 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Keyword | Recall@10 | 0.155854 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Keyword | Precision@10 | 0.233746 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Keyword | MRR@10 | 0.529796 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Hybrid RRF | nDCG@10 | 0.352677 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Hybrid RRF | MAP@10 | 0.133948 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Hybrid RRF | Recall@10 | 0.173419 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Hybrid RRF | Precision@10 | 0.255728 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Hybrid RRF | MRR@10 | 0.560061 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Hybrid RRF + Cohere | nDCG@10 | 0.397096 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Hybrid RRF + Cohere | MAP@10 | 0.153640 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Hybrid RRF + Cohere | Recall@10 | 0.190757 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Hybrid RRF + Cohere | Precision@10 | 0.286687 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| BEIR | NFCorpus — Hybrid RRF + Cohere | MRR@10 | 0.607545 | Completed; 323 judged queries | Hybrid RRF + Cohere |
| MTEB Retrieval | ArguAna | nDCG@10 | 0.501720 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | ArguAna | MAP@10 | 0.411710 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | ArguAna | Recall@10 | 0.790900 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | ArguAna | P@10 | 0.079090 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | ArguAna | MRR@10 | 0.411713 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | FiQA2018 | nDCG@10 | 0.368670 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | FiQA2018 | MAP@10 | 0.291410 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | FiQA2018 | Recall@10 | 0.441310 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | FiQA2018 | P@10 | 0.104480 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | FiQA2018 | MRR@10 | 0.445122 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | NFCorpus | nDCG@10 | 0.315940 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | NFCorpus | MAP@10 | 0.110480 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | NFCorpus | Recall@10 | 0.154990 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | NFCorpus | P@10 | 0.243340 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | NFCorpus | MRR@10 | 0.504042 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | SciFact | nDCG@10 | 0.645080 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | SciFact | MAP@10 | 0.595930 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | SciFact | Recall@10 | 0.783330 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | SciFact | P@10 | 0.088330 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | SciFact | MRR@10 | 0.604725 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | SCIDOCS | nDCG@10 | 0.216410 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | SCIDOCS | MAP@10 | 0.129380 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | SCIDOCS | Recall@10 | 0.230870 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | SCIDOCS | P@10 | 0.114000 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| MTEB Retrieval | SCIDOCS | MRR@10 | 0.359420 | Completed; test task | Only tested config: FastEmbed MiniLM semantic |
| RAGAS | FIQA | Faithfulness | 0.940833 | Completed; 30/30, 150/150 slots | Not a retrieval configuration |
| RAGAS | FIQA | Answer relevancy | 0.765251 | Completed; 30/30, 150/150 slots | Not a retrieval configuration |
| RAGAS | FIQA | Context precision | 0.766667 | Completed; 30/30, 150/150 slots | Not a retrieval configuration |
| RAGAS | FIQA | Context recall | 0.718969 | Completed; 30/30, 150/150 slots | Not a retrieval configuration |
| RAGAS | FIQA | Context utilization | 0.900000 | Completed; 30/30, 150/150 slots | Not a retrieval configuration |

## 8. Best-Performing Configurations

- **BEIR SciFact:** Hybrid RRF + Cohere `rerank-v5.0-fast`, based on the
  separate run with 300/300 requests successful. It achieved the highest
  recorded SciFact values among the completed configurations. The 188-claim
  qrels denominator is distinct from the 300 request count.
- **BEIR NFCorpus:** Hybrid RRF + Cohere `rerank-v5.0-fast`, with 323/323
  requests successful. It led the four completed configurations on all five
  reported metrics.
- **MTEB:** no comparative best can be selected because the completed run
  evaluates one configuration only: FastEmbed with
  `sentence-transformers/all-MiniLM-L6-v2`, 384 dimensions, and cosine
  similarity.
- **RAGAS FIQA:** not applicable. RAGAS evaluates answer/context quality
  dimensions and does not compare retrieval configurations in this saved
  report.

## 9. Technical Methodology and Evaluation Metrics

### Retrieval metrics

- **nDCG@10:** ranking quality in the first ten positions, discounted by rank
  and normalized against the ideal ordering. NFCorpus uses graded gains
  `2^relevance - 1`; SciFact uses binary evidence relevance.
- **MAP@10:** mean average precision truncated to ten results. BEIR uses
  positive qrels as relevant; the saved BEIR reports divide by all judged
  relevant documents for each eligible query.
- **Recall@10:** fraction of judged relevant documents retrieved in the top
  ten.
- **Precision@10 / P@10:** fraction of the first ten retrieved results that
  are relevant. The reports divide by ten.
- **MRR@10:** reciprocal rank of the first relevant result within the first
  ten.
- **RRF:** reciprocal rank fusion combines ranked semantic and keyword
  candidates; the saved BEIR configuration uses `k=60`.

MTEB is evaluated by its pinned official task runner; it reports task-level
retrieval scores and explicitly has `aggregate_score: false`. A value reported
for one MTEB task is not an average across the five tasks.

### RAGAS metrics

- **Faithfulness:** degree to which answer claims are supported by supplied
  contexts.
- **Answer relevancy:** semantic alignment of the generated answer with the
  question, using the configured embedding model.
- **Context precision:** relevance/usefulness of supplied contexts against the
  reference answer.
- **Context recall:** coverage of reference-answer claims by supplied
  contexts.
- **Context utilization:** supplementary measure of how supplied contexts
  support the generated answer; this run marks it as a no-reference metric.

## 10. Key Findings and Performance Analysis

1. **Hybrid retrieval helped on the two custom BEIR datasets.** RRF improved
   over either single retriever on the listed metrics for SciFact and
   NFCorpus. Cohere reranking further improved the complete configuration's
   saved top-10 results on both datasets.
2. **Dataset behavior differs.** NFCorpus nDCG@10 is below the SciFact score
   under each family’s own protocol. SciFact and NFCorpus have different
   qrels, relevance distributions, and metric details, so the difference
   should not be read as a direct head-to-head system comparison.
3. **MTEB results are task-dependent.** Within the five-task run, SciFact
   scores highest on nDCG@10 and SCIDOCS lowest. The run did not test multiple
   encoders or retrieval strategies, so it cannot identify a comparative
   winner.
4. **RAGAS shows strong support measures on this sample but weaker context
   recall.** Faithfulness and context utilization means are near 0.94 and
   0.90 respectively, while context recall is about 0.72. These are judged
   means over 30 examples, not guarantees about unseen users or domains.
5. **Status and denominator matter.** The SciFact metric denominator is 188
   judged claims, not all 300 input requests; MTEB tasks may have a larger
   loaded query pool than qrel count; and all RAGAS metric slots succeeded
   only after the documented recovery.

## 11. Limitations and Interpretation

- SciFact is a single BEIR dataset evaluation, not the complete BEIR suite.
  Its test claims with no positive evidence qrels are excluded from the
  reported macro averages.
- The isolated keyword method is a BM25 approximation, not the production
  PostgreSQL English full-text ranking path. The isolated retrieval harness
  does not reproduce production database/Qdrant operations or all production
  filters.
- A complete Cohere run is available for both SciFact and NFCorpus, but
  reranker results are historical and depend on the saved provider/model
  behavior. The incomplete SciFact mixed run is not included.
- MTEB scores are task-specific and use a particular pinned model artifact,
  runtime, task revision, and test split. No aggregate score is available,
  and no alternative MTEB configuration was compared.
- FIQA RAGAS uses only 30 examples. Metric means depend on the saved
  generated answers, contexts, judge/model behavior, and metric definitions.
  Full slot completion removes missing-score status but does not remove sample
  uncertainty or evaluator bias.
- None of these evaluations measures defence-domain retrieval or establishes
  production safety, operational reliability, throughput, latency, or
  enterprise readiness.
- The archive contains other benchmark-related material, including partial
  and diagnostic work, but those items are deliberately outside this
  completed-results reference.

## 12. Benchmark Reproducibility

The run artifacts preserve code, data revisions/checksums, model and runtime
metadata, configurations, task predictions, logs, request state, and
machine-readable metrics. Important pins include:

- BEIR semantic encoder: `sentence-transformers/all-MiniLM-L6-v2`, FastEmbed
  0.9.1, 384 dimensions; RRF `k=60`, candidate depth 30, metric cutoff 10.
- SciFact reranker: Cohere `rerank-v5.0-fast`; its complete-run metadata
  records 300 successful requests and the input checksums.
- NFCorpus dataset mirror revision:
  `b5026a0e96e8a7ac4f95f482a596389289d46269`; the original archive SHA-256 is
  `e2325ace35d02185a22e96bb52e72e62f2caf45a4975757c81a1c4087d8c59e9`.
- MTEB version 2.27.25, FastEmbed 0.9.1, ONNX revision and SHA-256 as listed
  above; per-task dataset revisions are listed in Section 5.
- RAGAS version 0.4.4, pinned FIQA revision, prompt/config hashes, original
  run metadata, and the distinct effective recovery settings are saved with
  the run.

For exact historical inputs and environment details, consult the original
artifact paths below rather than reconstructing configurations from this
summary. Rerunning the Cohere or Gemini stages would make external provider
requests and is not required to read or verify these saved results.

## 13. Original Artifact Locations

The historical artifact paths below are not included in this public-release
workspace. They refer to the original private repository's archived files.
They are retained as traceability references only.

All paths are relative to the repository root:

- **BEIR SciFact:** `benchmark_archive/beir/reports/` and
  `benchmark_archive/beir/results/scifact_baseline_v1/`,
  `benchmark_archive/beir/results/scifact_cohere_complete_v1/`.
- **BEIR NFCorpus:** `benchmark_archive/beir/reports/NFCORPUS_BASELINE_REPORT.md`
  and `benchmark_archive/beir/results/nfcorpus_baseline_v1/`.
- **MTEB:** `benchmark_archive/mteb/reports/MTEB_RETRIEVAL_RESULTS.md`,
  `benchmark_archive/mteb/config.json`, and
  `benchmark_archive/mteb/results/run_20261127T184940Z/` (including
  `native_mteb_results.json`, metadata, log, and predictions).
- **RAGAS FIQA:** `benchmark_archive/ragas/reports/RAGAS_FIQA_FINAL_RESULTS.md`
  and `benchmark_archive/ragas/runs/fiqa_fresh_v1/` (including
  `run_metadata.json`, `execution_metadata.json`, `metrics.json`,
  `metric_scores.jsonl`, generated answers, and evaluation samples).
- **Preserved historical tree:** `benchmark_archive/` contains the complete
  original `benchmark/` directory, including non-completed artifacts that are
  not reported as benchmark results here.

## 14. Final Summary

The completed record comprises two BEIR dataset evaluations with multiple
retrieval configurations, five task-level MTEB retrieval results, and one
30-example RAGAS FIQA evaluation. Hybrid RRF plus Cohere was the best
completed retrieval configuration on both custom BEIR datasets. The MTEB run
provides five independent task results for one semantic model configuration;
it has no aggregate. RAGAS FIQA achieved complete metric-slot coverage after
the saved failed-slot recovery. Every score in this reference is tied to its
dataset, task, metric, denominator, and original artifact location. No
cross-family composite score or unsupported generalization is claimed.

## 15. Detailed Configuration Reference

The tables below add configuration provenance to the completed results above.
All `benchmark_archive/...` paths refer to saved artifacts; they are cited
rather than rerun. Where a configuration fingerprint was not stored in a run
record, the SHA-256 shown is an audit-time hash of the named archived
configuration/metadata file bytes, not a claim that the original runner stored
that hash.

### 15.1 Table A — RAGAS FIQA run configuration

| Area | Completed-run setting | Provenance |
|---|---|---|
| Dataset | `vibrantlabsai/fiqa`, dataset configuration `ragas_eval_v3`, split `baseline`, revision `ec747e0a5aa49ab02f997236c9fd069cf51cc6dc`, 30 examples. | `benchmark_archive/ragas/runs/fiqa_fresh_v1/run_metadata.json`; `benchmark_archive/ragas/datasets/fiqa_ragas_eval_v3.jsonl`; `benchmark_archive/ragas/datasets/fiqa_ragas_eval_v3.source.json` |
| Exact evaluation IDs | `FIQA-001` through `FIQA-030`, inclusive (30 IDs, in order). | `benchmark_archive/ragas/runs/fiqa_fresh_v1/run_metadata.json`; `benchmark_archive/ragas/runs/fiqa_fresh_v1/evaluation_samples.jsonl` |
| Generation | Google Gemini model `gemini-3.5-flash-lite`; temperature `0.2`; required finish reason `STOP`; HTTP timeout `90,000` ms; Google GenAI HTTP retry attempts `1`. No generation `max_output_tokens` value is recorded in the run configuration or passed by the RAGAS generation script. | `benchmark_archive/ragas/runs/fiqa_fresh_v1/run_metadata.json`; `benchmark_archive/ragas/runs/fiqa_fresh_v1/generation_outputs.jsonl`; `benchmark_archive/ragas/scripts/fresh_fiqa_evaluation.py` |
| Generation prompt | The archived snapshot contains the exact geoRAG grounded-answer template (evidence-only answer, citation labels, no unsupported facts). Generation template digest: `0303b7c6b6fa4c801321279b82d4310293fb9089179f1d31eb7ac76c9467c70f`. | `benchmark_archive/ragas/runs/fiqa_fresh_v1/prompt_snapshot.json`; `benchmark_archive/ragas/runs/fiqa_fresh_v1/run_metadata.json` |
| Judge | Google Gemini model `gemini-3.5-flash-lite`; temperature `0.01`; HTTP timeout `90` seconds; OpenAI-compatible client retries `0`; HTTP transport retries `0`. Archived dependency: `google-genai` `2.34.0`. The explicit provider field is not separately serialized; Google is identified by the Gemini model and the pinned Google GenAI dependency. | `benchmark_archive/ragas/runs/fiqa_fresh_v1/run_metadata.json`; `benchmark_archive/ragas/runs/fiqa_fresh_v1/request_events.jsonl`; `benchmark_archive/ragas/scripts/fresh_fiqa_evaluation.py` |
| Frozen judge output | Structured JSON via Instructor; frozen output limit `1,024` tokens; `top_p=0.1`; Instructor internal attempts `1`; runner max attempts per operation `3`. The timeout and retry-layer settings above are separate from this metric-operation attempt count. | `benchmark_archive/ragas/runs/fiqa_fresh_v1/run_metadata.json`; `benchmark_archive/ragas/scripts/fresh_fiqa_evaluation.py` |
| Answer Relevancy embeddings | `sentence-transformers/all-MiniLM-L6-v2`, runtime FastEmbed. The RAGAS config does not pin an exact embedding artifact revision. | `benchmark_archive/ragas/runs/fiqa_fresh_v1/run_metadata.json`; `benchmark_archive/ragas/requirements.txt` |
| RAGAS metrics | Faithfulness; Answer Relevancy (`strictness=3`); Context Precision; Context Recall; supplementary no-reference Context Utilization. Metric input fields and definitions are in the table below. | `benchmark_archive/ragas/runs/fiqa_fresh_v1/run_metadata.json` |
| Versions | Python `3.11.9`; RAGAS `0.4.4`; FastEmbed `0.9.1`; Google GenAI `2.34.0`; Instructor `1.3.2`; datasets `5.2.0`; HTTPX `0.29.0`; Hugging Face Hub `1.33.0`; NumPy `2.4.6`; OpenAI `1.109.1`; python-dotenv `1.2.4`. | `benchmark_archive/ragas/runs/fiqa_fresh_v1/run_metadata.json`; dependency ranges in `benchmark_archive/ragas/requirements.txt` |
| Recorded fingerprints | Dataset manifest SHA-256 `83b943b34eb1f547339e8d5f17e3c2b38c3b3c09ae84e6e6c40ee6eb201ac33a`; source metadata SHA-256 `c26c245e9bcb1394a95595b6dd40db51e3905ab81e1fa8a230daa0041c21d796`; frozen configuration SHA-256 `49ea969318333da72b9f0331bd987c2a05611afd403dc00a9275be569c7e8838`; recorded prompt digest `268166bde150a21d6a167b9143a94e7acfcbecb96612f539f674e6aa47ab24f8`; generation-template SHA-256 as above. | `benchmark_archive/ragas/runs/fiqa_fresh_v1/run_metadata.json`; source metadata in `benchmark_archive/ragas/datasets/fiqa_ragas_eval_v3.source.json` |

The recorded `prompts_sha256`/`prompt_snapshot_sha256` value is
`268166bde150a21d6a167b9143a94e7acfcbecb96612f539f674e6aa47ab24f8`.
Separately, the raw archived `prompt_snapshot.json` byte hash recorded by the
recovery manifest is
`c9516ce506d11630d73e4f8b178aaf6a7f3d13bd61a81b36ec08fb603c69e9db`.
The archive does not document why the logical prompt digest differs from the
raw-file digest; both values are retained here with their distinct labels.

### 15.2 RAGAS metric inputs and archived prompt instructions

The complete prompt definitions, schemas, examples, and instructions are
preserved in
`benchmark_archive/ragas/runs/fiqa_fresh_v1/prompt_snapshot.json`. The
run-level metric configuration and input keys are in
`benchmark_archive/ragas/runs/fiqa_fresh_v1/run_metadata.json`.

| Metric | Configured inputs and recorded configuration | Prompt/instruction template in the archived snapshot |
|---|---|---|
| Faithfulness | `user_input`, `response`, `retrieved_contexts`; share of response claims supported by contexts. | `statement_generator_prompt` decomposes the answer into statements; `nli_statement_prompt` asks the judge to return binary support verdicts with reasoning. |
| Answer Relevancy | `user_input`, `response`; generated-question cosine similarity; embedding `sentence-transformers/all-MiniLM-L6-v2`; `strictness=3`. | `AnswerRelevancePrompt` asks for a question answerable from the response and whether the response is noncommittal. |
| Context Precision | `user_input`, `reference`, `retrieved_contexts`; context usefulness against the reference answer. | `ContextPrecisionPrompt` asks whether each supplied context was useful in arriving at the answer and requests a binary verdict with JSON output. |
| Context Recall | `user_input`, `reference`, `retrieved_contexts`; fraction of reference claims attributable to context. | `ContextRecallPrompt` decomposes/classifies reference statements against the context with binary verdicts and reasoning. |
| Context Utilization | `user_input`, `response`, `retrieved_contexts`; supplementary no-reference metric. | Uses the archived `ContextPrecisionPrompt` form with the generated response as the answer input; it is not the reference-based Context Precision input. |

No separate per-metric temperature, token ceiling, or non-default scoring
parameter is serialized for these metric classes beyond the judge settings
and Answer Relevancy strictness listed above. Such unstored parameters are
not inferred from library defaults.

### 15.3 RAGAS saved per-example scores and distribution

The following values are the final saved successful scores from
`benchmark_archive/ragas/runs/fiqa_fresh_v1/metric_scores.jsonl`, including
the 14 scores recovered after the original generation stage. `NA` denotes no
score; there are no `NA` cells in the final authoritative file.

| Evaluation ID | Faithfulness | Answer Relevancy | Context Precision | Context Recall | Context Utilization |
|---|---:|---:|---:|---:|---:|
| FIQA-001 | 1 | 0.945172168436794 | 0.9999999999 | 0.888888888888889 | 0.9999999999 |
| FIQA-002 | 0.875 | 0.793968755796253 | 0.9999999999 | 1 | 0.9999999999 |
| FIQA-003 | 1 | 0.830155817004343 | 0.9999999999 | 1 | 0.9999999999 |
| FIQA-004 | 1 | 0.867682943626874 | 0.9999999999 | 1 | 0.9999999999 |
| FIQA-005 | 1 | 0.719564288366643 | 0 | 0 | 0.9999999999 |
| FIQA-006 | 1 | 0.88221481984057 | 0.9999999999 | 0.333333333333333 | 0.9999999999 |
| FIQA-007 | 1 | 0.86581768841952 | 0.9999999999 | 1 | 0.9999999999 |
| FIQA-008 | 0.6 | 0 | 0 | 0 | 0 |
| FIQA-009 | 1 | 0.791789889554479 | 0.9999999999 | 0.636363636363636 | 0.9999999999 |
| FIQA-010 | 1 | 0.921125676745684 | 0.9999999999 | 1 | 0.9999999999 |
| FIQA-011 | 1 | 0.816526243069048 | 0.9999999999 | 1 | 0.9999999999 |
| FIQA-012 | 1 | 0.480144820258911 | 0 | 0.5 | 0.9999999999 |
| FIQA-013 | 1 | 0.957437051350134 | 0.9999999999 | 0.380952380952381 | 0.9999999999 |
| FIQA-014 | 1 | 0.918407319646882 | 0.9999999999 | 1 | 0.9999999999 |
| FIQA-015 | 1 | 0.869215936752548 | 0.9999999999 | 1 | 0.9999999999 |
| FIQA-016 | 0.9 | 0.863920477299207 | 0.9999999999 | 1 | 0.9999999999 |
| FIQA-017 | 1 | 0.863492270343631 | 0.9999999999 | 1 | 0.9999999999 |
| FIQA-018 | 1 | 0.583876821510948 | 0 | 0 | 0.9999999999 |
| FIQA-019 | 1 | 0.632819544636203 | 0.9999999999 | 1 | 0.9999999999 |
| FIQA-020 | 1 | 0.614855594057108 | 0.9999999999 | 0.375 | 0.9999999999 |
| FIQA-021 | 0.75 | 0 | 0 | 0 | 0 |
| FIQA-022 | 0.5 | 0.903829769560648 | 0.9999999999 | 1 | 0.9999999999 |
| FIQA-023 | 1 | 0.788246372338228 | 0.9999999999 | 1 | 0.9999999999 |
| FIQA-024 | 1 | 0.766186634844498 | 0 | 0 | 0.9999999999 |
| FIQA-025 | 1 | 0.757941248347447 | 0.9999999999 | 1 | 0.9999999999 |
| FIQA-026 | 1 | 0.945008593446614 | 0.9999999999 | 1 | 0.9999999999 |
| FIQA-027 | 1 | 0.992029600391544 | 0.9999999999 | 1 | 0.9999999999 |
| FIQA-028 | 0.8 | 0.951599700146169 | 0 | 1 | 0 |
| FIQA-029 | 0.8 | 0.832471419707489 | 0.9999999999 | 1 | 0.9999999999 |
| FIQA-030 | 1 | 0.802029889289563 | 0.9999999999 | 0.454545454545455 | 0.9999999999 |

Means below retain the original final scores from `metrics.json`; median,
minimum, and maximum were calculated from the 30 saved per-example scores
above. The independently recalculated means agree with the archived values
within floating-point summation precision.

| Metric | Mean (preserved final score) | Median | Minimum | Maximum | Final successful / failed / pending |
|---|---:|---:|---:|---:|---:|
| Faithfulness | 0.9408333333333334 | 1 | 0.5 | 1 | 30 / 0 / 0 |
| Answer Relevancy | 0.7652510451595993 | 0.831313618355916 | 0 | 0.9920296003915441 | 30 / 0 / 0 |
| Context Precision | 0.7666666665899996 | 0.9999999999 | 0 | 0.9999999999 | 30 / 0 / 0 |
| Context Recall | 0.7189694564694565 | 1 | 0 | 1 | 30 / 0 / 0 |
| Context Utilization | 0.8999999999099993 | 0.9999999999 | 0 | 0.9999999999 | 30 / 0 / 0 |

Before recovery, the 14 failed slots were: `FIQA-004/faithfulness`;
`FIQA-013/context_recall`; `FIQA-013/faithfulness`;
`FIQA-014/context_recall`; `FIQA-018/context_recall`;
`FIQA-020/faithfulness`; `FIQA-023/answer_relevancy`;
`FIQA-023/context_utilization`; `FIQA-023/faithfulness`;
`FIQA-024/answer_relevancy`; `FIQA-024/context_precision`;
`FIQA-024/faithfulness`; `FIQA-027/faithfulness`; and
`FIQA-030/context_recall`. The failure audit classifies eight terminal
failures as incomplete structured output and six as exhausted HTTP 429
responses. The final score file has 150 successes, zero failed, zero pending,
and zero unknown-outcome slots. Retry responses are scores now present in
that final file; they do not overwrite the 136 originally successful scores.
Sources: `benchmark_archive/ragas/reports/RAGAS_FAILURE_AUDIT.md`,
`benchmark_archive/ragas/runs/fiqa_fresh_v1/errors.json`,
`benchmark_archive/ragas/runs/fiqa_fresh_v1/metric_scores.jsonl`, and
`benchmark_archive/ragas/runs/fiqa_fresh_v1/metrics.json`.

### 15.4 Table E — Frozen historical settings versus effective recovery

| Setting | Frozen generation / scoring configuration | Effective final failed-slot recovery | Provenance |
|---|---|---|---|
| Generation | Gemini `gemini-3.5-flash-lite`, temperature `0.2`, finish reason required `STOP`, 90-second HTTP timeout; generation token limit not recorded. | Not rerun or changed. | `benchmark_archive/ragas/runs/fiqa_fresh_v1/run_metadata.json`; `benchmark_archive/ragas/runs/fiqa_fresh_v1/execution_metadata.json`; `benchmark_archive/ragas/scripts/fresh_fiqa_evaluation.py` |
| Judge model / temperature | Gemini `gemini-3.5-flash-lite`, temperature `0.01`. | Same judge model and temperature. | Same run metadata and execution metadata |
| Judge output and timeout | JSON structured output, `max_tokens=1024`, `top_p=0.1`; HTTP timeout `90` seconds; Instructor max attempts `1`; runner max attempts per operation `3`. | Output limit `2048`; timeout remains `90` seconds; one additional retry cycle; failed slots only; unknown outcomes not retried. | `benchmark_archive/ragas/runs/fiqa_fresh_v1/run_metadata.json`; `benchmark_archive/ragas/runs/fiqa_fresh_v1/execution_metadata.json`; `benchmark_archive/ragas/reports/RAGAS_FIQA_FINAL_RESULTS.md`; `benchmark_archive/ragas/scripts/fresh_fiqa_evaluation.py` |
| Request pacing and waits | Sequential; `7` seconds between request starts; `Retry-After` respected; shared 429 cooldown; automatic retry wait capped at `300` seconds; pause after three consecutive rate-limit failures. | Sequential; `12` seconds between request starts; retry failed only; no unknown-outcome retry. One additional retry cycle; the same 90-second request timeout and cooldown policy. | Run metadata and execution metadata above; `benchmark_archive/ragas/scripts/fresh_fiqa_evaluation.py` |
| Outcomes | 30/30 generations; 136/150 metric slots successful, 14 failed. Historical judge counters before recovery: 290 HTTP requests, 270 status 200, 20 status 429, and 34 incomplete-output failures. | Generation remains 30/30; 14 missing metric slots recovered; 150/150 final metric slots successful. Recovery added 24 successful judge HTTP requests, no 429s and no incomplete-output failures. Cumulative final counters: 314 judge requests, 294 status 200, 20 status 429. | `benchmark_archive/ragas/reports/RAGAS_FIQA_CURRENT_STATUS.md`; `benchmark_archive/ragas/reports/RAGAS_FIQA_FINAL_RESULTS.md`; `benchmark_archive/ragas/runs/fiqa_fresh_v1/execution_metadata.json` |
| Separate earlier recovery attempt | Not part of the frozen main-run score file. | `fiqa_fresh_v1_recovery_attempt4_20261127` is a distinct, hash-bound attempt: 30-second pacing, stop after three consecutive HTTP 429 responses, eight attempt records (one successful, seven failed); its records were not merged into the final main-run result. | `benchmark_archive/ragas/runs/fiqa_fresh_v1_recovery_attempt4_20261127/recovery_manifest.json`; `benchmark_archive/ragas/reports/RAGAS_FIQA_CURRENT_STATUS.md` |

Frozen configuration hash remains
`49ea969318333da72b9f0331bd987c2a05611afd403dc00a9275be569c7e8838`.
The final effective judge configuration is recorded separately in
`execution_metadata.json`; it is not substituted for the frozen generation
and initial-scoring configuration. The final report, failure investigation,
reliability improvements, and code review are preserved at
`benchmark_archive/ragas/reports/RAGAS_FIQA_FINAL_RESULTS.md`,
`RAGAS_FIQA_FINAL_REPORT.md`, `RAGAS_FAILURE_AUDIT.md`,
`RAGAS_RELIABILITY_IMPROVEMENTS.md`, `RAGAS_FINAL_RELIABILITY_FIXES.md`,
`RAGAS_FINAL_CODE_REVIEW.md`, and
`RAGAS_TECHNICAL_ROOT_CAUSE_ANALYSIS.md`.

## 16. Retrieval Benchmark Configuration Tables

BEIR configurations below belong to the isolated archived harness. They did
not connect to PostgreSQL or Qdrant. The exact artifact revision of the
FastEmbed model was not pinned in the BEIR run metadata; the saved identifier
is the model name only. The BEIR archive implements its own BM25 and @10
evaluation rather than recording a versioned BEIR evaluator package. The
audit-time metadata-file SHA-256 values below are reproducibility fingerprints
of those saved JSON files, not original runner config hashes.

### 16.1 Table B — BEIR retrieval configuration comparison

| Dataset / tested configuration | Embedding, dimensions, similarity | Keyword retrieval and preprocessing | Candidate depth and fusion | Reranker and final cutoff | Evaluator, fallback, configuration fingerprint and source |
|---|---|---|---|---|---|
| SciFact — Semantic | `sentence-transformers/all-MiniLM-L6-v2`; 384; cosine; FastEmbed `0.9.1`; exact model artifact revision not recorded. | Not used. | Semantic top 30; no fusion. | None; metric cutoff 10. | Isolated local binary @10 metric implementation; no provider fallback. `run_metadata.json` audit SHA-256 `9b9a011ed40dac076813cd9eaa4a095137bbbae55d9f8cdd0f1743cac2087adf`. Sources: `benchmark_archive/beir/scripts/scifact_baseline.py`; `benchmark_archive/beir/results/scifact_baseline_v1/run_metadata.json`. |
| SciFact — Keyword | No embedding. | Isolated BM25; tokenizer lowercases and extracts `[A-Za-z0-9]+`; removes the script's fixed English stopword set; basic suffix rules for `ies`, `sses`, `s`, `ing`, and `ed`; BM25 `k1=1.5`, `b=0.75`; title plus abstract text. | Keyword top 30; no fusion. | None; metric cutoff 10. | Same isolated binary evaluator; no fallback. Same metadata hash and sources as SciFact Semantic. |
| SciFact — Hybrid RRF | Same 384-D cosine FastEmbed semantic branch plus the isolated BM25 branch. | Same BM25/tokenization parameters as SciFact Keyword. | Semantic top 30 plus keyword top 30; RRF `1/(60+rank)`, `k=60`; fused pool top 30. | None; metric cutoff 10. | Same isolated binary evaluator; no reranker fallback. Same metadata hash and sources as SciFact Semantic. |
| SciFact — Hybrid RRF + Cohere (complete run) | Same semantic model name, dimensions, and cosine similarity; exact BEIR artifact revision not recorded. | Same BM25/tokenization parameters as above. | Same top-30 branches and RRF `k=60`; Cohere receives 30 fused candidates (`top_n=30`). | Cohere `rerank-v5.0-fast` through the v2 HTTP endpoint; cutoff 10. Complete run had 300/300 successful reranks; the complete run did not need fallback. RRF fallback is the script's failure behavior in other runs. | Isolated binary @10 evaluator; retry limit 3, 7-second minimum request interval, pause after 3 consecutive 429 responses. `run_metadata.json` audit SHA-256 `7a98e738abaf0c85975531c9198e7b3121517f874b79a23b23ae666d94a0b2e1`. Sources: `benchmark_archive/beir/scripts/cohere_rerun.py`; `benchmark_archive/beir/results/scifact_cohere_complete_v1/run_metadata.json`; `benchmark_archive/beir/reports/SCIFACT_COHERE_COMPLETE_REPORT.md`. |
| NFCorpus — Semantic | `sentence-transformers/all-MiniLM-L6-v2`; 384; cosine; FastEmbed `0.9.1`; exact model artifact revision not recorded. | Not used. | Semantic top 30; no fusion. | None; metric cutoff 10. | Isolated custom metric implementation matching the saved NFCorpus @10 protocol; no fallback. `run_metadata.json` audit SHA-256 `a376b775f07f4afc6aa6074a390d94e1f0def0458d4c3563386c1a8df8315abe`. Sources: `benchmark_archive/beir/scripts/nfcorpus_baseline.py`; `benchmark_archive/beir/scripts/scifact_baseline.py`; `benchmark_archive/beir/results/nfcorpus_baseline_v1/run_metadata.json`. |
| NFCorpus — Keyword | No embedding. | Same isolated BM25/tokenizer as the SciFact harness (`k1=1.5`, `b=0.75`); document text is stripped title plus stripped text joined by newline; query text is stripped before retrieval. | Keyword top 30; no fusion. | None; metric cutoff 10. | Same isolated NFCorpus evaluator; no fallback. Same metadata hash and sources as NFCorpus Semantic. |
| NFCorpus — Hybrid RRF | Same 384-D cosine FastEmbed semantic branch plus isolated BM25. | Same BM25 parameters; NFCorpus corpus title and body are joined with newline. | Semantic top 30 plus keyword top 30; RRF `1/(60+rank)`, `k=60`; fused pool top 30. | None; metric cutoff 10. | Same isolated evaluator; no reranker fallback. Same metadata hash and sources as NFCorpus Semantic. |
| NFCorpus — Hybrid RRF + Cohere | Same semantic model and BM25 branches as NFCorpus Hybrid RRF. | Same isolated BM25 parameters. | Same RRF `k=60`; 30 fused candidates passed to Cohere (`top_n=30`). | Cohere `rerank-v5.0-fast`; final cutoff 10. Saved run had 323/323 successful requests and no fallback. | Isolated custom NFCorpus @10 metrics; 7-second request interval, 323 requests, zero retries and zero HTTP 429s. Same NFCorpus metadata hash and sources as NFCorpus Semantic; report: `benchmark_archive/beir/reports/NFCORPUS_BASELINE_REPORT.md`. |

The BM25 preprocessing and constants are directly defined in
`benchmark_archive/beir/scripts/scifact_baseline.py`; NFCorpus imports and
uses that implementation. SciFact semantic text is title followed by abstract
sentences. NFCorpus semantic text is the pinned corpus text as saved by the
adapter. For both, semantic embedding receives the original query text rather
than the BM25 token stream. These are benchmark-only preparation paths, not
production preprocessing.

SciFact source files are SHA-256-pinned in the run metadata. NFCorpus metadata
records the Hugging Face mirror revision, the original v1 archive SHA-256 and
MD5, and the corpus/query Parquet SHA-256 values. Dataset hashes and counts
remain in `benchmark_archive/beir/results/scifact_baseline_v1/run_metadata.json`
and `benchmark_archive/beir/results/nfcorpus_baseline_v1/run_metadata.json`.
No separate immutable JSON configuration file or saved configuration digest
exists for each BEIR retrieval variant; the metadata-file hashes above are
provided as audit-time file fingerprints.

The BEIR evaluator is the local Python implementation in the cited scripts;
no separate BEIR package version is recorded. Saved runtime metadata reports
Python `3.11.9`, FastEmbed `0.9.1`, HTTPX `0.28.1`, NumPy `2.4.6`, pandas
`3.1.0`, PyArrow `25.0.1`, and python-dotenv `1.2.2`. The archived BEIR
requirements file has a PyArrow upper bound below `24.0`, while the completed
run metadata records `25.0.1`; the saved runtime version is reported here
without treating the requirements range as the installed environment.

### 16.2 Table C — MTEB configuration and per-task subsections

The completed run used MTEB `2.27.25`, FastEmbed `0.9.1`, and FastEmbed's
ONNX CPU runtime. The adapter's model metadata sets a 256-token maximum. The
model was
`sentence-transformers/all-MiniLM-L6-v2`, 384 dimensions, ONNX artifact
revision `d13954661f83248295ba75c1ed411eef3b7b936e` and ONNX SHA-256
`BBD7B466F6D58E646FDC2BD5FD67B2F5E93C0B687011BD4548C420F7BD46F0C5`;
the Hugging Face Sentence Transformers revision was
`1110a243fdf4706b3f48f1d95db1a4f5529b4d41`. Encoding batch size was 32,
corpus chunk size 5,000, query/document prefixes were `none`, and similarity
was cosine. There was no BM25, RRF, or reranker in this MTEB run. The runner
records the official @10 metrics but does not record a separate candidate
retrieval depth setting. This run's `run_config.json` audit-time SHA-256 is
`4ea5b5b4d2ff35fbb8d69d0b8aeed7ef42ef3d2e993805d4341abb3c49ef4978`;
the static task config `benchmark_archive/mteb/config.json` has SHA-256
`49656183c17d377a52ba50a1ff5c70d74d6eaf5ce96d587b4e346f3c52435331`.
These were computed from the archived file bytes; they are not saved
run-generated config-hash fields.

| MTEB task | Dataset revision and split | Task-specific preprocessing / result coverage | Source |
|---|---|---|---|
| ArguAna | `mteb/arguana`, revision `c22ab2a51041ffd869aaddef7af8d8215647e41a`; `test`. | Shared semantic-only config; no query or document prefix. | `benchmark_archive/mteb/config.json`; `benchmark_archive/mteb/results/run_20261127T184940Z/run_config.json`; `benchmark_archive/mteb/datasets/mteb-cache/results/sentence-transformers__all-MiniLM-L6-v2/d13954661f83248295ba75c1ed411eef3b7b936e/experiments/exp_ada3436dcee9042c/ArguAna.json` |
| FiQA2018 | `mteb/fiqa`, revision `27a168819829fe9bcd655c2df245fb19452e8e06`; `test`. | Shared semantic-only config; 38 empty corpus texts were retained by the adapter. | `benchmark_archive/mteb/config.json`; `benchmark_archive/mteb/results/run_20261127T184940Z/run_config.json`; `benchmark_archive/mteb/results/run_20261127T184940Z/predictions/FiQA2018_predictions.json` |
| NFCorpus | `mteb/nfcorpus`, revision `ec0fa4fe99da2ff19ca1214b7966684033a58814`; `test`. | Shared semantic-only config; no additional task-specific retrieval setting recorded. | `benchmark_archive/mteb/config.json`; `benchmark_archive/mteb/results/run_20261127T184940Z/run_config.json`; `benchmark_archive/mteb/results/run_20261127T184940Z/predictions/NFCorpus_predictions.json` |
| SciFact | `mteb/scifact`, revision `d56462d0e63a25450459c4f213e49ffdb866f7f9`; `test`. | Shared semantic-only config; no additional task-specific retrieval setting recorded. | `benchmark_archive/mteb/config.json`; `benchmark_archive/mteb/results/run_20261127T184940Z/run_config.json`; `benchmark_archive/mteb/results/run_20261127T184940Z/predictions/SciFact_predictions.json` |
| SCIDOCS | `mteb/scidocs`, revision `f8c2fcf00f625baaa80f62ec5bd9e1fff3b8ae88`; `test`. | Shared semantic-only config; 344 empty corpus texts were retained by the adapter. | `benchmark_archive/mteb/config.json`; `benchmark_archive/mteb/results/run_20261127T184940Z/run_config.json`; `benchmark_archive/mteb/results/run_20261127T184940Z/predictions/SCIDOCS_predictions.json` |

#### MTEB ArguAna

Completed on the `test` split with the shared pinned MiniLM/FastEmbed
semantic configuration above; no lexical retrieval or reranker was tested on
this task. Source: `benchmark_archive/mteb/results/run_20261127T184940Z/`.

#### MTEB FiQA2018

Completed on the `test` split with the shared semantic configuration. Empty
document texts were allowed and preserved as corpus entries; this is the only
task-specific input handling explicitly recorded for this dataset. Source:
`benchmark_archive/mteb/scripts/fastembed_adapter.py` and
`benchmark_archive/mteb/results/run_20261127T184940Z/`.

#### MTEB NFCorpus

Completed on the `test` split with the shared semantic configuration. No
separate BM25/RRF, reranker, filter, or task-specific preprocessing
configuration was run. Source: `benchmark_archive/mteb/config.json` and
`benchmark_archive/mteb/results/run_20261127T184940Z/`.

#### MTEB SciFact

Completed on the `test` split with the shared semantic configuration. This
MTEB task is separate from the custom BEIR SciFact configurations in
Section 16.1; no BEIR keyword or Cohere settings are attributed to MTEB.
Source: `benchmark_archive/mteb/config.json` and
`benchmark_archive/mteb/results/run_20261127T184940Z/`.

#### MTEB SCIDOCS

Completed on the `test` split with the shared semantic configuration. The
adapter retained 344 empty document texts. Source:
`benchmark_archive/mteb/scripts/fastembed_adapter.py` and
`benchmark_archive/mteb/results/run_20261127T184940Z/`.

The MTEB dependencies and output are preserved in
`benchmark_archive/mteb/requirements.txt`,
`benchmark_archive/mteb/results/run_20261127T184940Z/environment.json`,
`native_mteb_results.json`, and the per-task prediction files. The benchmark
uses the task runner, not production PostgreSQL/Qdrant retrieval.

## 17. Production Retrieval Architecture (Inspected Source)

This section describes the actual backend implementation, not the isolated
BEIR/MTEB configs. Configuration keys and source files are provided per row.
The benchmark runs did not execute this end-to-end retrieval path.

| Production setting / stage | Exact inspected value and source key | Production or isolated benchmark setting | Used in a completed evaluation? |
|---|---|---|---|
| PostgreSQL lexical retrieval | `websearch_to_tsquery("english", query.strip())`; `to_tsvector("english", DocumentChunk.content)`; matches with `@@`; orders by `ts_rank_cd` descending; caps at the passed `limit`. No BM25 `k1`/`b` is used in this path. | Production; `backend/app/services/retrieval_service.py::keyword_search`. | No completed BEIR/MTEB evaluation used this SQL path. RAGAS FIQA supplied contexts from dataset reference contexts and records `retrieval_stage=not_run`. |
| Qdrant semantic retrieval | Collection `georag_chunks` (`COLLECTION_NAME`); vector query endpoint `/collections/georag_chunks/points/query`; sends `limit`, includes payload, excludes returned vectors. Embeds the stripped query. | Production; `backend/app/services/retrieval_service.py::semantic_search`; `backend/app/services/vector_store.py`. | No completed BEIR/MTEB run used the production Qdrant collection. |
| Embedding model and size | FastEmbed `sentence-transformers/all-MiniLM-L6-v2`; `EMBEDDING_DIMENSIONS=384`; `EMBEDDING_BATCH_SIZE=32`; the production code specifies a model name but no exact artifact revision. | Production source constants in `backend/app/services/embedding_service.py`; MTEB uses a separately pinned benchmark adapter artifact. | Model family is shared by the completed MTEB/BEIR semantic branches, but those were isolated benchmark encoders, not production database/Qdrant retrieval. |
| Qdrant collection dimension/distance | `ensure_collection()` checks vector `size == EMBEDDING_DIMENSIONS` (384) and `distance.upper() == "COSINE"` if the collection already exists. The function does not create a missing collection and has no caller in the inspected `backend/app` path. Actual deployed collection configuration is therefore not verified by source inspection. | Production expected invariant; `backend/app/services/vector_store.py::ensure_collection`. | No completed evaluation verified or queried the production collection. |
| Other Qdrant collection/index settings | HNSW, quantization, on-disk mode, shard/replica count, payload indexes, and creation-time collection configuration: **Not established in inspected configuration.** | Production deployment state; no corresponding setting in inspected retrieval source. | Not verified or evaluated. |
| Chunking | Page-aware, character-based: `TARGET_CHUNK_SIZE=1200`, `MAX_CHUNK_SIZE=1500`, `CHUNK_OVERLAP=200`; paragraph/sentence/whitespace boundary selection; page provenance retained. | Production; constants in `backend/app/services/chunking.py`; invoked by `backend/app/services/documents.py`. | Not used by BEIR/MTEB. FIQA RAGAS contexts were supplied by the dataset, not produced through document ingestion. |
| Document text preparation | Non-empty extracted page text is stripped, joined by two newlines, then chunked; chunk metadata stores source pages and character boundaries. PostgreSQL chunk inserts use `BATCH_SIZE=50`. | Production; `backend/app/services/chunking.py`; `backend/app/services/documents.py`. | Not used by completed BEIR/MTEB; not part of FIQA's supplied-context generation. |
| Vector indexing | FastEmbed batches of 32; deterministic Qdrant point ID is UUIDv5 of `georag:chunk:{chunk_id}`; point payload contains document/version/chunk IDs, page range, text and metadata; upsert uses `wait=true`, then point IDs are verified. | Production; `backend/app/services/vector_ingestion.py`; `backend/app/services/embedding_service.py`; `backend/app/services/vector_store.py`. | Not used by the completed isolated retrieval evaluations. |
| Keyword preprocessing | PostgreSQL English web-search query parsing and English `tsvector` configuration as above; no separate stopword/stemming/BM25 constants are configured in application code. | Production; `backend/app/services/retrieval_service.py::keyword_search`. | No completed retrieval evaluation used this implementation. |
| Benchmark-only keyword preprocessing | The BEIR harness instead uses its own lowercasing/alphanumeric tokenizer, fixed stopword list, suffix stemmer and BM25 `k1=1.5`, `b=0.75`. | Isolated benchmark only; `benchmark_archive/beir/scripts/scifact_baseline.py`. | Yes, for completed BEIR SciFact and NFCorpus runs only. |
| Query validation and processing | `/api/search` and `/api/ask` accept 1–2,000 characters, strip outer whitespace, and accept optional `document_id`/`version_id`. Comparison questions beginning `compare` or `contrast` are split into at most two topics using the implemented pattern. `build_evidence_queries()` exists but has no caller in the inspected backend path. No LLM query rewriting is performed by `hybrid_search`. | Production; `backend/app/main.py::SearchRequest`; `backend/app/services/retrieval_service.py`. | The production query-processing path was not exercised by BEIR/MTEB; FIQA did not run retrieval. |
| Metadata filtering | Optional `document_id` and `version_id` restrictions are applied to Qdrant payload filters and PostgreSQL joined chunk/version records. | Production; `backend/app/services/retrieval_service.py::semantic_search` and `keyword_search`; request model in `backend/app/main.py`. | Not evaluated by completed BEIR/MTEB; FIQA used supplied public dataset contexts. |
| Per-retriever candidate depth | `candidate_limit = max(limit * 3, 10)` for each semantic and keyword list for each split topic. With API `limit` 1–20, that is 10–60 candidates per branch/topic. | Production; `backend/app/services/retrieval_service.py::hybrid_search`; API range in `backend/app/main.py::SearchRequest`. | Not evaluated as production retrieval in the completed runs. BEIR's fixed top-30 is isolated and must not be substituted for this formula. |
| Hybrid fusion | Reciprocal Rank Fusion adds `1/(rrf_k+rank)` for each branch occurrence; default `rrf_k=60`; candidates are deduplicated by `chunk_id` before ranking. | Production; `backend/app/services/retrieval_service.py::hybrid_search`. | No completed evaluation used the production PostgreSQL+Qdrant fusion path. BEIR used a separate RRF implementation with fixed top-30 inputs. |
| Cohere reranking | HTTP Cohere v2 endpoint, model `rerank-v5.0-fast`, request timeout `20.0` seconds; `top_n=len(results)` (all unique fused candidates). | Production; constants and request in `backend/app/services/retrieval_service.py::rerank_results`. | Completed BEIR Cohere runs use the same named model but independent benchmark scripts and candidate pools; production API was not used. |
| Reranker fallback | Missing `COHERE_API_KEY`, no usable text, HTTP status, timeout, network/request error, invalid response, or other rerank exception returns descending RRF order tagged `rrf_fallback`; failure is logged. | Production; `backend/app/services/retrieval_service.py::rrf_fallback` and `rerank_results`. | The fallback is production behavior; only equivalent isolated benchmark fallback behavior was observed in the incomplete SciFact attempt, not through the production service. |
| Retrieval failure outside reranking | Qdrant request timeout is `30.0` seconds. Qdrant/SQL retrieval errors are not converted to a keyword-only or semantic-only result by `hybrid_search`; API exceptions are returned as an error (the `/api/ask` general failure path is HTTP 502). | Production; `backend/app/services/qdrant_service.py::qdrant_request`; `backend/app/main.py`. | Not evaluated. |
| Final top-k and topic coverage | API `limit` default `5`, valid range 1–20; results are reranked, reserve the best-ranked item for each comparison topic when possible, then fill by reranker order and return at most `limit`. | Production; `backend/app/main.py::SearchRequest`; `backend/app/services/retrieval_service.py::hybrid_search`. | No completed benchmark used this configurable production cutoff. BEIR/MTEB reported @10 using separate evaluators. |
| Context provenance and assembly | `/api/ask` rechecks retrieved chunk/document/version relationships in PostgreSQL, drops missing/mismatched provenance and empty text, then passes the remaining selected passages to answer generation. Prompt assembly labels passages `[S1]...`, includes document/version/chunk/page IDs and text. Empty evidence returns the fixed “could not find relevant evidence” response. | Production; `backend/app/main.py::ask_documents`; `backend/app/services/llm_service.py::generate_grounded_answer`. | RAGAS invokes the production answer-generation function, but its captured contexts are public FIQA reference contexts and retrieval is explicitly `not_run`; this does not evaluate production retrieval/context selection. |
| Production generation settings | `GEMINI_MODEL` is read from the environment; no model value is set in inspected non-secret production config. Generation temperature `0.2`; up to 3 attempts for configured retryable HTTP statuses `{429,500,502,503,504}` with exponential waits of 2 and 4 seconds; no explicit output-token limit in the call. | Production; `backend/app/services/llm_service.py`; `GEMINI_MODEL`/`GEMINI_API_KEY` environment keys. | FIQA RAGAS independently loaded `GEMINI_MODEL` and recorded `gemini-3.5-flash-lite`, temperature `0.2`, but used its own evaluator-side generation call and supplied FIQA reference contexts. It did not invoke the production generation function or retrieval service. The current deployment model value is not established. |
| Evidence relevance threshold | `evidence_relevance_shadow_threshold` default `0.10`, environment override key `EVIDENCE_RELEVANCE_SHADOW_THRESHOLD`; used for shadow logging only, not to filter response contexts. Actual environment override is not established. | Production; setting and use in `backend/app/main.py`. | Not used as a retrieval threshold in completed BEIR/MTEB or FIQA RAGAS. |
| Database/Qdrant deployment configuration | PostgreSQL URL key `DATABASE_URL`; Qdrant URL/key `QDRANT_URL` and `QDRANT_API_KEY`; resolved endpoint, credentials, actual database indexes and live collection state are not reported here. | Production environment values intentionally not inspected; key reads in `backend/app/database.py` and `backend/app/services/qdrant_service.py`. | No completed benchmark connected to the production database or Qdrant. |

The final FIQA evaluator itself establishes the context boundary:
`benchmark_archive/ragas/scripts/fresh_fiqa_evaluation.py` constructs evidence
from each query's `reference_contexts`, saves those same values as
`retrieved_contexts`, and generates through its own Gemini client. The
evaluation samples and generation outputs retain those contexts. Thus FIQA
RAGAS did not run production document retrieval, chunking or indexing and did
not invoke `backend/app/services/llm_service.py`. The older capture metadata
at `benchmark_archive/ragas/runs/archive/previous_incomplete_run/capture_metadata.json`
also explicitly records the pinned public FIQA context source and
`retrieval_stage=not_run`; it is archival corroboration, not the final run's
own metadata.

## 18. Traceability and Unverified Settings

### Archived files reviewed

- **RAGAS inputs/configuration:** `benchmark_archive/ragas/README.md`,
  `requirements.txt`, `datasets/fiqa_ragas_eval_v3.jsonl`,
  `datasets/fiqa_ragas_eval_v3.source.json`,
  `runs/fiqa_fresh_v1/run_metadata.json`,
  `execution_metadata.json`, `evaluation_samples.jsonl`,
  `generation_outputs.jsonl`, `metric_scores.jsonl`, `metrics.json`,
  `prompt_snapshot.json`, `request_events.jsonl`, and `errors.json`.
- **RAGAS recovery and reports:** `benchmark_archive/ragas/runs/fiqa_fresh_v1_recovery_attempt4_20261127/`
  (manifest, attempt events, request events and recovery results) and reports
  `RAGAS_FIQA_FINAL_RESULTS.md`, `RAGAS_FIQA_FINAL_REPORT.md`,
  `RAGAS_FIQA_CURRENT_STATUS.md`, `RAGAS_FAILURE_AUDIT.md`,
  `RAGAS_RELIABILITY_IMPROVEMENTS.md`, `RAGAS_FINAL_RELIABILITY_FIXES.md`,
  `RAGAS_FINAL_CODE_REVIEW.md`, and
  `RAGAS_TECHNICAL_ROOT_CAUSE_ANALYSIS.md`.
- **BEIR:** `benchmark_archive/beir/scripts/`, `requirements.txt`,
  `results/scifact_baseline_v1/`, `results/scifact_cohere_complete_v1/`,
  `results/nfcorpus_baseline_v1/`, and the three completed-run reports under
  `benchmark_archive/beir/reports/`.
- **MTEB:** `benchmark_archive/mteb/config.json`,
  `requirements.txt`, `scripts/run_mteb_retrieval.py`,
  `scripts/fastembed_adapter.py`, and
  `results/run_20261127T184940Z/` including environment, run config, native
  results, logs and five task prediction files.
- **Production:** `backend/app/main.py`, `database.py`,
  `services/retrieval_service.py`, `embedding_service.py`, `chunking.py`,
  `documents.py`, `ingestion_pipeline.py`, `vector_ingestion.py`,
  `vector_store.py`, `qdrant_service.py`, and `llm_service.py`.

### Values not established in inspected configuration

- The exact FastEmbed model artifact revision used by BEIR is not in those
  BEIR run records; only its model name and FastEmbed version are recorded.
- A versioned BEIR evaluation-library package is not recorded; the archived
  scripts implement the retrieval metrics locally.
- A separate MTEB candidate depth beyond the task runner's saved @10 metric
  cutoff is not recorded.
- A generation output-token ceiling for FIQA RAGAS is not recorded.
- The raw prompt snapshot SHA differs from the run metadata's recorded
  logical prompt digest; the archived digesting convention is not explained.
- Other live Qdrant collection properties (HNSW, quantization, shard/replica
  settings, on-disk settings and payload indexes) and the currently deployed
  collection values were not verified. Source checks an existing collection
  for 384 dimensions and cosine distance but does not create it, and that
  check has no caller in the inspected backend application path.
- The current production environment's `GEMINI_MODEL`, database/Qdrant
  endpoint values, and any environment overrides are not established in
  inspected non-secret configuration.
- No production retrieval or generation implementation was verified as
  having been executed in a completed end-to-end evaluation. BEIR and MTEB
  used isolated benchmark retrieval. RAGAS FIQA used its evaluator-side
  Gemini generation implementation with supplied public FIQA contexts and
  did not run production retrieval or invoke the production generation
  function.

## 19. Documentation Audit Validation

- Existing benchmark scores, results, findings and statuses in Sections 1–14
  were preserved; the new RAGAS per-example scores were read from the saved
  `metric_scores.jsonl`, and the added median/minimum/maximum values were
  calculated from those saved scores.
- This documentation-only change does not modify benchmark result files,
  archived run data, source code, production settings, or dependency files.
- Every setting in the added tables has an archived metadata/script or
  production source path; missing values are labelled as not established
  rather than inferred.
- No benchmark, evaluation, external API, database or Qdrant request was run
  for this audit. No commit or push was made.
