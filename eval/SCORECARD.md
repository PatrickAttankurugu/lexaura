# LEXAURA evaluation scorecard

Generated 2026-12-16 by `python scripts/evaluate.py`. Golden set version 4.0. Corpus: 36 documents (23 official, 13 synthetic summaries), 5946 chunks.
Embeddings `all-MiniLM-L6-v2`, reranker `cross-encoder/ms-marco-MiniLM-L-6-v2`, top_k 5.

## 1. Retrieval ablation, core set

30 answerable questions from the 3.0 set. No LLM involved, so this section is deterministic.

| Configuration | Doc hit@1 | Doc hit@5 | Passage hit@5 | MRR | Official share | Latency |
|---|---|---|---|---|---|---|
| Dense only | 90.0% | 100.0% | 96.7% | 0.862 | 74.7% | 154 ms |
| BM25 only | 96.7% | 100.0% | 93.3% | 0.840 | 76.0% | 9 ms |
| Hybrid (RRF) | 93.3% | 100.0% | 100.0% | 0.933 | 74.7% | 158 ms |
| Dense + rerank | 93.3% | 100.0% | 100.0% | 0.950 | 71.3% | 3243 ms |
| **Hybrid + rerank** | 93.3% | 100.0% | 100.0% | 0.923 | 71.3% | 2727 ms |

Bold is the production configuration. Doc hit: an expected instrument is in the top 5. Passage hit: a returned passage is from an expected instrument and contains an expected fact. MRR is over the first passage hit. With 30 questions, one question moves a rate by 3.3 points, so gaps of that size between configurations are within noise.

## 1b. Retrieval ablation, hard set

16 answerable hard questions: multi-hop (two instruments needed), negation and exception questions, and paraphrases with little word overlap. All instruments@5: every instrument a multi-hop question needs is in the top 5.

| Configuration | Doc hit@1 | Doc hit@5 | Passage hit@5 | All instruments@5 (multi-hop) | MRR | Official share | Latency |
|---|---|---|---|---|---|---|---|
| Dense only | 68.8% | 100.0% | 31.2% | 87.5% | 0.193 | 92.5% | 129 ms |
| BM25 only | 75.0% | 100.0% | 25.0% | 12.5% | 0.172 | 91.3% | 7 ms |
| Hybrid (RRF) | 75.0% | 100.0% | 37.5% | 75.0% | 0.172 | 92.5% | 138 ms |
| Dense + rerank | 75.0% | 100.0% | 31.2% | 75.0% | 0.250 | 87.5% | 2562 ms |
| **Hybrid + rerank** | 62.5% | 100.0% | 37.5% | 75.0% | 0.255 | 91.3% | 3006 ms |

Production configuration by question type:

| Type | Questions | Passage hit@5 | MRR |
|---|---|---|---|
| multi_hop | 8 | 37.5% | 0.219 |
| negation | 6 | 50.0% | 0.389 |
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
