"""Tests for the grounding / faithfulness layer.

The embedding-dependent orchestration is separated from the pure scoring math.
These tests drive the pure core with hand-built vectors so verdicts are exact
and no model is loaded.
"""

from backend.generation.grounding import (
    _cosine,
    _lexical_overlap,
    _claim_weight,
    aggregate_grounding,
    build_claim_verdicts,
    extract_claims,
)


# --- extract_claims --------------------------------------------------------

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
    # Bare bold headers are not claims.
    assert not any(c.strip() in ("Direct Answer", "Regulatory Requirements") for c in claims)


def test_extract_claims_ignores_trivial_fragments():
    answer = "Yes.\nNo.\nThe Central Bank of Nigeria requires enhanced due diligence for PEPs."
    claims = extract_claims(answer)
    assert any("enhanced due diligence" in c for c in claims)
    # One- or two-word fragments aren't claims worth grounding.
    assert "Yes." not in claims


def test_extract_claims_empty():
    assert extract_claims("") == []
    assert extract_claims("**Header**\n\n") == []


# --- lexical overlap & weighting ------------------------------------------

def test_lexical_overlap_identical():
    assert _lexical_overlap("customer due diligence", "customer due diligence") == 1.0


def test_lexical_overlap_disjoint():
    assert _lexical_overlap("apple orange", "regulatory threshold") == 0.0


def test_claim_weight_boosts_citations_and_numbers():
    plain = _claim_weight("Banks should monitor transactions regularly.")
    cited = _claim_weight("Section 3.2 of the CBN Regulations 2022 sets the threshold at NGN 5,000,000.")
    assert cited > plain


# --- cosine ----------------------------------------------------------------

def test_cosine_orthogonal_and_parallel():
    assert abs(_cosine([1, 0], [0, 1])) < 1e-9
    assert abs(_cosine([1, 0], [1, 0]) - 1.0) < 1e-9


# --- build_claim_verdicts (pure, synthetic vectors) ------------------------

def test_build_claim_verdicts_verified_when_similar():
    claims = ["The threshold is NGN 5,000,000."]
    units = [{"text": "The threshold is NGN 5,000,000.", "source_index": 0, "source_title": "CBN Reg"}]
    claim_vecs = [[1.0, 0.0]]
    unit_vecs = [[1.0, 0.0]]  # identical direction -> cosine 1.0
    verdicts = build_claim_verdicts(claims, units, claim_vecs, unit_vecs, threshold=0.45)
    assert verdicts[0]["verified"] is True
    assert verdicts[0]["source_index"] == 0
    assert verdicts[0]["supporting_span"] == "The threshold is NGN 5,000,000."


def test_build_claim_verdicts_unverified_when_dissimilar():
    claims = ["Banks must freeze sanctioned assets within 24 hours."]
    units = [{"text": "Mobile money tier limits differ by provider.", "source_index": 0, "source_title": "X"}]
    claim_vecs = [[1.0, 0.0]]
    unit_vecs = [[0.0, 1.0]]  # orthogonal -> cosine 0, and no lexical overlap
    verdicts = build_claim_verdicts(claims, units, claim_vecs, unit_vecs, threshold=0.45)
    assert verdicts[0]["verified"] is False
    assert verdicts[0]["source_index"] is None


def test_build_claim_verdicts_picks_best_unit():
    claims = ["Enhanced due diligence applies to politically exposed persons."]
    units = [
        {"text": "unrelated text about reporting", "source_index": 0, "source_title": "A"},
        {"text": "Enhanced due diligence applies to politically exposed persons.", "source_index": 1, "source_title": "B"},
    ]
    claim_vecs = [[1.0, 0.0]]
    unit_vecs = [[0.0, 1.0], [1.0, 0.0]]
    verdicts = build_claim_verdicts(claims, units, claim_vecs, unit_vecs, threshold=0.45)
    assert verdicts[0]["source_index"] == 1
    assert verdicts[0]["source_title"] == "B"


# --- aggregate_grounding ---------------------------------------------------

def test_aggregate_all_verified_is_high():
    verdicts = [
        {"claim": "a", "verified": True, "weight": 1.0, "similarity": 0.9},
        {"claim": "b", "verified": True, "weight": 1.5, "similarity": 0.8},
    ]
    result = aggregate_grounding(verdicts)
    assert result["score"] == 1.0
    assert result["level"] == "high"
    assert result["verified_claims"] == 2
    assert result["total_claims"] == 2


def test_aggregate_none_verified_is_low():
    verdicts = [
        {"claim": "a", "verified": False, "weight": 1.0, "similarity": 0.1},
        {"claim": "b", "verified": False, "weight": 1.0, "similarity": 0.2},
    ]
    result = aggregate_grounding(verdicts)
    assert result["score"] == 0.0
    assert result["level"] == "low"


def test_aggregate_weights_cited_claims_more():
    # The unverified claim carries far more weight, so the score should be low
    # even though half the claims (by count) are verified.
    verdicts = [
        {"claim": "plain", "verified": True, "weight": 1.0, "similarity": 0.9},
        {"claim": "cited", "verified": False, "weight": 4.0, "similarity": 0.2},
    ]
    result = aggregate_grounding(verdicts)
    assert result["score"] < 0.3


def test_aggregate_empty_returns_zero_safely():
    result = aggregate_grounding([])
    assert result["score"] == 0.0
    assert result["total_claims"] == 0
    assert result["level"] == "low"
