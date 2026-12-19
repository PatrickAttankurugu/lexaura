# LEXAURA evaluation scorecard

Generated 2026-12-19 by `python scripts/evaluate.py`. Golden set version 4.0. Corpus: 36 documents (23 official, 13 synthetic summaries), 5946 chunks.
Embeddings `all-MiniLM-L6-v2`, reranker `cross-encoder/ms-marco-MiniLM-L-6-v2`, top_k 5.

## 1. Retrieval ablation, core set

30 answerable questions from the 3.0 set. No LLM involved, so this section is deterministic.

| Configuration | Doc hit@1 | Doc hit@5 | Passage hit@5 | MRR | Official share | Latency |
|---|---|---|---|---|---|---|
| Dense only | 90.0% | 100.0% | 96.7% (83% to 99%) | 0.862 | 74.7% | 141 ms |
| BM25 only | 96.7% | 100.0% | 93.3% (79% to 98%) | 0.840 | 76.0% | 6 ms |
| Hybrid (RRF) | 93.3% | 100.0% | 100.0% (89% to 100%) | 0.933 | 74.7% | 143 ms |
| Dense + rerank | 93.3% | 100.0% | 100.0% (89% to 100%) | 0.950 | 71.3% | 909 ms |
| **Hybrid + rerank** | 93.3% | 100.0% | 100.0% (89% to 100%) | 0.923 | 71.3% | 991 ms |
| Hybrid + rerank, official text only | 73.3% | 86.7% | 76.7% (59% to 88%) | 0.680 | 100.0% | 1198 ms |

Bold is the production configuration. Doc hit: an expected instrument is in the top 5. Passage hit: a returned passage is from an expected instrument and contains an expected fact. MRR is over the first passage hit. The range after each passage hit rate is its 95% Wilson interval. With 30 questions, one question moves a rate by 3.3 points, so gaps of that size between configurations are within noise.

## 1b. Retrieval ablation, hard set

16 answerable hard questions: multi-hop (two instruments needed), negation and exception questions, and paraphrases with little word overlap. All instruments@5: every instrument a multi-hop question needs is in the top 5.

| Configuration | Doc hit@1 | Doc hit@5 | Passage hit@5 | All instruments@5 (multi-hop) | MRR | Official share | Latency |
|---|---|---|---|---|---|---|---|
| Dense only | 68.8% | 100.0% | 31.2% (14% to 56%) | 87.5% | 0.193 | 92.5% | 131 ms |
| BM25 only | 75.0% | 100.0% | 31.2% (14% to 56%) | 12.5% | 0.203 | 91.3% | 7 ms |
| Hybrid (RRF) | 75.0% | 100.0% | 43.8% (23% to 67%) | 75.0% | 0.187 | 92.5% | 139 ms |
| Dense + rerank | 75.0% | 100.0% | 37.5% (18% to 61%) | 75.0% | 0.281 | 87.5% | 1000 ms |
| **Hybrid + rerank** | 62.5% | 100.0% | 50.0% (28% to 72%) | 75.0% | 0.349 | 91.3% | 1118 ms |
| Hybrid + rerank, official text only | 68.8% | 100.0% | 50.0% (28% to 72%) | 75.0% | 0.349 | 100.0% | 1237 ms |

Production configuration by question type:

| Type | Questions | Passage hit@5 | MRR |
|---|---|---|---|
| multi_hop | 8 | 37.5% | 0.219 |
| negation | 6 | 83.3% | 0.639 |
| paraphrase | 2 | 0.0% | 0.000 |

With 16 questions, one question moves a rate by 6.2 points, so gaps of that size between configurations are within noise.

## 2. Abstention at the relevance gate

Relevance threshold 0.3 on the best reranked passage. No LLM involved.

| Question type | Count | Correct behaviour | Rate |
|---|---|---|---|
| Core, answerable (should pass) | 30 | 30 passed | 100.0% |
| Hard, answerable (should pass) | 16 | 15 passed | 93.8% |
| Out of scope (should decline) | 8 | 7 declined | 87.5% |
| In-domain, not in corpus (decline expected from the generator) | 8 | 1 declined at the gate | 12.5% |

Lowest core answerable score 0.905; highest out-of-scope score 0.918. The threshold was chosen on the core question set, so the core rates are an upper bound on what to expect from unseen questions.

In-domain questions the corpus cannot answer are on topic, so the gate is not expected to catch most of them. Whether the generator then declines is measured in the generation section.

## 3. Generation

Carried over from the generation run of 2026-12-16. Sections 1 and 2 above were re-measured on 2026-12-19 without calling the model, so the numbers below describe that earlier run and were scored by the harness as it was then.

62 questions run through `claude-sonnet-5-5` on 2026-12-16: 46 answerable, 16 that should be declined.

| Metric | Score |
|---|---|
| Faithfulness: groundedness (weighted share of claims supported by the passages) | 82.8% |
| Faithfulness: claims fully supported | 78.3% |
| Correctness: expected facts present in the answer | 92.7% |
| Correctness: LLM judge rating | 71.2% |
| Citation precision (the cited passage supports the claim) | 80.8% |
| Citation coverage (claims carrying a citation) | 87.7% |
| Answers citing a passage number that does not exist | 0 of 39 |
| Abstention: should-decline questions declined (gate 8, model 7) | 93.8% |
| Answerable questions wrongly declined | 7 of 46 |

Mean end-to-end latency 12998 ms. The judge is the same model as the generator, so treat it as a soft signal. A model decline is detected by a pattern match on the Direct Answer section (is_model_decline).

Run cost: 92 LLM calls, 182,422 input and 62,685 output tokens, USD 0.99. Measured from the API's token counts for every call in the run (answers and judge), priced at the list price of claude-sonnet-5-5.

| Subset | Answered | Groundedness | Expected facts | Citation precision |
|---|---|---|---|---|
| core | 29 | 82.1% | 95.4% | 79.1% |
| hard | 10 | 84.6% | 85.0% | 85.6% |
