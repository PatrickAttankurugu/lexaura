# LEXAURA evaluation scorecard

Generated 2026-11-22. Corpus: 36 documents (23 official, 13 synthetic summaries), 5946 chunks.
Embeddings `all-MiniLM-L6-v2`, reranker `cross-encoder/ms-marco-MiniLM-L-6-v2`, top_k 5.

## 1. Retrieval ablation

30 in-scope questions. No LLM involved, so this section is deterministic.

| Configuration | Doc hit@1 | Doc hit@5 | Passage hit@5 | MRR | Official share | Latency |
|---|---|---|---|---|---|---|
| Dense only | 90.0% | 100.0% | 96.7% | 0.862 | 74.7% | 137 ms |
| BM25 only | 96.7% | 100.0% | 93.3% | 0.840 | 76.0% | 5 ms |
| Hybrid (RRF) | 93.3% | 100.0% | 100.0% | 0.933 | 74.7% | 142 ms |
| Dense + rerank | 93.3% | 100.0% | 100.0% | 0.950 | 71.3% | 1058 ms |
| **Hybrid + rerank** | 93.3% | 100.0% | 100.0% | 0.923 | 71.3% | 1238 ms |

Bold is the production configuration. Doc hit: an expected instrument is in the top 5. Passage hit: a returned passage is from an expected instrument and contains an expected fact. MRR is over the first passage hit. With 30 questions, one question moves a rate by 3.3 points, so gaps of that size between configurations are within noise.

## 2. Abstention

Relevance threshold 0.3 on the best reranked passage.

| Question type | Count | Correct behaviour | Rate |
|---|---|---|---|
| In scope (should answer) | 30 | 30 answered | 100.0% |
| Out of scope (should decline) | 8 | 7 declined | 87.5% |

Lowest in-scope score 0.905; highest out-of-scope score 0.918. The threshold was chosen on this same question set, so these rates are an upper bound on what to expect from unseen questions.

## 3. Generation

Not run yet. This section needs LLM quota: `python scripts/evaluate.py --limit 15 --no-judge`.
