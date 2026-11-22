"""Tests for citations and the grounding / faithfulness layer.

The embedding-dependent orchestration is separate from the scoring logic. These
tests drive the pure core with hand-built vectors, so verdicts are exact and no
model is loaded.
"""

from backend.generation.citations import analyze_citations, extract_citations, strip_citations
from backend.generation.grounding import (
    _claim_weight,
    _cosine,
    _lexical_overlap,
    aggregate_grounding,
    build_claim_verdicts,
    extract_claim_records,
    extract_claims,
    extract_figures,
    source_figures,
)

# --- citations ---------------------------------------------------------------

def test_extract_citations_handles_all_marker_shapes():
    text = "Banks verify identity [1]. PEPs need approval [2][4]. Reports are filed [3, 5]. See [Source 2]."
    assert extract_citations(text) == [1, 2, 4, 3, 5, 2]


def test_strip_citations_leaves_clean_prose():
    assert strip_citations("Banks verify identity [1] before onboarding [2, 3].") == "Banks verify identity before onboarding."


def test_analyze_citations_flags_fabricated_reference():
    summary = analyze_citations("Rule A applies [1]. Rule B applies [7].", num_sources=3)
    assert summary["cited_sources"] == [1]
    assert summary["invalid_citations"] == [7]
    assert summary["uncited_sources"] == [2, 3]
    assert summary["total_markers"] == 2


def test_analyze_citations_no_markers():
    summary = analyze_citations("An answer with no citations at all.", num_sources=2)
    assert summary["total_markers"] == 0 and summary["uncited_sources"] == [1, 2]


# --- claim extraction ---------------------------------------------------------

def test_extract_claims_skips_markdown_headers():
    answer = (
        "**Direct Answer**\n"
        "Banks must verify customer identity before opening an account.\n"
        "**Regulatory Requirements**\n"
        "- The threshold is NGN 5,000,000 per transaction.\n"
    )
    claims = extract_claims(answer)
    assert any("verify customer identity" in c for c in claims)
    assert any("NGN 5,000,000" in c for c in claims)
    assert not any(c.strip() in ("Direct Answer", "Regulatory Requirements") for c in claims)


def test_extract_claims_ignores_trivial_fragments():
    claims = extract_claims("Yes.\nNo.\nThe Central Bank of Nigeria requires enhanced due diligence for PEPs.")
    assert any("enhanced due diligence" in c for c in claims)
    assert "Yes." not in claims


def test_extract_claims_empty():
    assert extract_claims("") == []
    assert extract_claims("**Direct Answer**\n\n") == []


def test_claim_records_keep_citations_and_strip_markers():
    records, _ = extract_claim_records("Banks must verify customer identity before onboarding [2][3].")
    assert records[0]["citations"] == [2, 3]
    assert "[" not in records[0]["text"]


def test_bibliography_is_not_scored_as_claims():
    answer = (
        "**Direct Answer**\n"
        "Banks must verify customer identity before onboarding [1].\n"
        "**Key References**\n"
        "- [1] CBN Customer Due Diligence Regulations (Nigeria, 2023)\n"
    )
    claims = extract_claims(answer)
    assert len(claims) == 1
    assert "Due Diligence Regulations" not in claims[0]


def test_abstention_sentences_are_counted_not_scored():
    answer = (
        "Banks must verify customer identity before onboarding [1].\n"
        "The passages do not state the penalty for failing to do so.\n"
        "This point should be confirmed in the official gazette before relying on it."
    )
    records, abstentions = extract_claim_records(answer)
    assert len(records) == 1
    assert abstentions == 2


# --- figures -----------------------------------------------------------------

def test_extract_figures_normalises_amounts_and_scales():
    assert "5000000" in extract_figures("The threshold is NGN 5,000,000 per transaction.")
    assert "5000000" in extract_figures("The threshold is 5 million naira.")
    assert "24" in extract_figures("Reports must be filed within 24 hours.")
    assert "7" in extract_figures("Institutions have 7 days to respond.")
    assert "12" in extract_figures("Section 12 sets out the duty.")


def test_extract_figures_ignores_bare_single_digits():
    assert extract_figures("There are 3 conditions that apply to each customer.") == set()


def test_source_figures_cover_number_words_and_scaled_forms():
    figures = source_figures("A report shall be made within twenty-four hours for amounts above 10 million.")
    assert {"24", "10", "10000000"} <= figures


# --- similarity helpers ---------------------------------------------------------

def test_lexical_overlap_identical():
    assert _lexical_overlap("customer due diligence", "customer due diligence") == 1.0


def test_lexical_overlap_disjoint():
    assert _lexical_overlap("apple orange", "regulatory threshold") == 0.0


def test_claim_weight_boosts_figure_bearing_claims():
    plain = _claim_weight("Banks should monitor transactions regularly.")
    figure = _claim_weight("Section 3.2 sets the threshold at NGN 5,000,000.")
    assert figure > plain


def test_cosine_orthogonal_and_parallel():
    assert _cosine([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert abs(_cosine([1.0, 2.0], [2.0, 4.0]) - 1.0) < 1e-9
    assert _cosine([0.0, 0.0], [1.0, 1.0]) == 0.0


# --- build_claim_verdicts (pure, synthetic vectors) -----------------------------

UNITS = [
    {"text": "Institutions must verify customer identity.", "source_index": 0, "source_title": "CBN Regs"},
    {"text": "The reporting threshold is NGN 10,000,000.", "source_index": 1, "source_title": "NFIU Guide"},
]
UNIT_VECS = [[1.0, 0.0], [0.0, 1.0]]


def test_verdict_supported_when_similar():
    verdicts = build_claim_verdicts(
        ["Institutions must verify customer identity."], UNITS, [[1.0, 0.0]], UNIT_VECS, threshold=0.45
    )
    v = verdicts[0]
    assert v["status"] == "supported" and v["verified"] is True
    assert v["source_title"] == "CBN Regs"
    assert v["supporting_span"] == UNITS[0]["text"]


def test_verdict_unsupported_when_dissimilar():
    verdicts = build_claim_verdicts(
        ["The moon is made of green cheese entirely."], UNITS, [[-1.0, -1.0]], UNIT_VECS, threshold=0.45
    )
    v = verdicts[0]
    assert v["status"] == "unsupported" and v["verified"] is False
    assert v["source_title"] is None and v["supporting_span"] is None


def test_verdict_picks_best_unit():
    verdicts = build_claim_verdicts(
        ["A claim about reporting thresholds."], UNITS, [[0.1, 0.99]], UNIT_VECS, threshold=0.45
    )
    assert verdicts[0]["source_index"] == 1


def test_wrong_figure_is_caught_even_when_wording_matches():
    """The case embeddings cannot see: same sentence, different amount."""
    known = source_figures(UNITS[1]["text"])
    verdicts = build_claim_verdicts(
        ["The reporting threshold is NGN 5,000,000."],
        UNITS, [[0.0, 1.0]], UNIT_VECS, threshold=0.45, known_figures=known,
    )
    v = verdicts[0]
    assert v["status"] == "partial"
    assert v["verified"] is False
    assert v["missing_figures"] == ["5000000"]


def test_right_figure_passes_the_figure_check():
    known = source_figures(UNITS[1]["text"])
    verdicts = build_claim_verdicts(
        ["The reporting threshold is NGN 10,000,000."],
        UNITS, [[0.0, 1.0]], UNIT_VECS, threshold=0.45, known_figures=known,
    )
    assert verdicts[0]["status"] == "supported"
    assert verdicts[0]["missing_figures"] == []


def test_citation_supported_only_when_the_cited_passage_backs_the_claim():
    claim = ["Institutions must verify customer identity."]
    right = build_claim_verdicts(claim, UNITS, [[1.0, 0.0]], UNIT_VECS, 0.45, claim_citations=[[1]])
    wrong = build_claim_verdicts(claim, UNITS, [[1.0, 0.0]], UNIT_VECS, 0.45, claim_citations=[[2]])
    uncited = build_claim_verdicts(claim, UNITS, [[1.0, 0.0]], UNIT_VECS, 0.45)
    assert right[0]["citation_supported"] is True
    assert wrong[0]["citation_supported"] is False
    # The claim is still true of the sources; only the citation is wrong.
    assert wrong[0]["status"] == "supported"
    assert uncited[0]["citation_supported"] is None


# --- aggregate_grounding --------------------------------------------------------

def _v(status: str, weight: float = 1.0, citations=None, citation_supported=None) -> dict:
    return {
        "claim": "c", "status": status, "verified": status == "supported", "weight": weight,
        "citations": citations or [], "citation_supported": citation_supported,
    }


def test_aggregate_all_supported_is_high():
    result = aggregate_grounding([_v("supported"), _v("supported")])
    assert result["score"] == 1.0 and result["level"] == "high"
    assert result["verified_claims"] == 2 and result["total_claims"] == 2


def test_aggregate_none_supported_is_low():
    result = aggregate_grounding([_v("unsupported"), _v("unsupported")])
    assert result["score"] == 0.0 and result["level"] == "low"
    assert result["unsupported_claims"] == 2


def test_aggregate_partial_earns_half_credit():
    result = aggregate_grounding([_v("supported"), _v("partial")])
    assert result["score"] == 0.75
    assert result["partial_claims"] == 1


def test_aggregate_weights_figure_claims_more():
    # One plain supported claim (w=1) and one unsupported figure claim (w=2): 1/3.
    result = aggregate_grounding([_v("supported", 1.0), _v("unsupported", 2.0)])
    assert abs(result["score"] - 1 / 3) < 0.01
    assert result["level"] == "low"


def test_aggregate_citation_coverage_and_precision():
    result = aggregate_grounding([
        _v("supported", citations=[1], citation_supported=True),
        _v("supported", citations=[2], citation_supported=False),
        _v("supported"),
        _v("unsupported"),
    ])
    assert result["citation_coverage"] == 0.5
    assert result["citation_precision"] == 0.5


def test_aggregate_empty_returns_zero_safely():
    result = aggregate_grounding([], abstentions=2)
    assert result["score"] == 0.0 and result["total_claims"] == 0
    assert result["claims"] == [] and result["abstentions"] == 2
    assert result["citation_precision"] is None
