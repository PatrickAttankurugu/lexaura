"""Pydantic request/response models for the API."""

from enum import Enum

from pydantic import BaseModel, Field


class Jurisdiction(str, Enum):
    """Valid jurisdiction values for filtering."""

    ALL = "all"
    NIGERIA = "nigeria"
    GHANA = "ghana"
    KENYA = "kenya"
    SOUTH_AFRICA = "south_africa"
    INTERNATIONAL = "international"


class QueryRequest(BaseModel):
    """Request model for regulatory Q&A queries."""

    question: str = Field(..., min_length=1, max_length=500, description="The compliance question")
    jurisdiction: str = Field(
        default="all",
        description="Jurisdiction filter: all, nigeria, ghana, kenya, south_africa, international",
    )
    top_k: int = Field(default=5, ge=1, le=20, description="Number of sources to retrieve")
    include_trace: bool = Field(
        default=False,
        description="When true, include the RAG pipeline trace (query expansion, candidate scores) in the response",
    )
    include_full_context: bool = Field(
        default=False,
        description="When true, include the complete untruncated retrieved chunk text on each source",
    )


class SourceDocument(BaseModel):
    """A retrieved source document with metadata."""

    title: str
    body: str
    country: str
    year: int
    snippet: str
    relevance_score: float
    provenance: str = Field(
        default="official_document",
        description="Source provenance: 'official_document' (verbatim regulation) or 'synthetic_fallback' (hand-authored summary text)",
    )
    full_text: str | None = Field(
        default=None,
        description="Complete untruncated retrieved chunk text (only set when include_full_context=true)",
    )


class ConfidenceBreakdown(BaseModel):
    """Confidence scoring breakdown for answer quality."""

    source_coverage: float = Field(description="How well sources cover the question (0-1)")
    citation_density: float = Field(description="Density of specific regulatory citations in the answer (0-1)")
    jurisdiction_match: float = Field(description="How well sources match requested jurisdiction (0-1)")
    overall: float = Field(description="Overall confidence score (0-1)")
    level: str = Field(description="Human-readable level: high, medium, low")
    groundedness: float | None = Field(
        default=None,
        description="Verified groundedness: fraction of answer claims supported by retrieved sources (0-1)",
    )


class ClaimVerdict(BaseModel):
    """Verification verdict for a single claim in an answer."""

    claim: str
    verified: bool
    similarity: float = Field(description="Best support similarity to a source passage (0-1)")
    source_index: int | None = Field(default=None, description="Index into the answer's sources list")
    source_title: str | None = None
    supporting_span: str | None = Field(default=None, description="The source passage that supports this claim")


class GroundingResult(BaseModel):
    """Faithfulness verification of an answer against its retrieved sources."""

    score: float = Field(description="Overall groundedness (0-1)")
    level: str = Field(description="high, medium, low")
    verified_claims: int
    total_claims: int
    claims: list[ClaimVerdict] = Field(default_factory=list)


class QueryResponse(BaseModel):
    """Response model for regulatory Q&A queries."""

    answer: str
    sources: list[SourceDocument]
    category: str
    processing_time_ms: int
    jurisdiction_filter: str
    confidence: ConfidenceBreakdown | None = None
    grounding: GroundingResult | None = None
    follow_up_questions: list[str] = Field(default_factory=list)
    risk_level: str | None = Field(default=None, description="Risk classification: low, medium, high, critical")
    trace: dict | None = Field(default=None, description="Optional RAG pipeline trace (when include_trace=true)")


class CompareRequest(BaseModel):
    """Request model for multi-jurisdiction comparison."""

    topic: str = Field(..., min_length=1, max_length=500, description="The regulatory topic to compare")
    jurisdictions: list[str] = Field(
        ...,
        min_length=2,
        max_length=5,
        description="List of jurisdictions to compare",
    )
    top_k: int = Field(default=3, ge=1, le=10, description="Sources per jurisdiction")


class JurisdictionComparison(BaseModel):
    """Comparison data for a single jurisdiction."""

    jurisdiction: str
    summary: str
    key_requirements: list[str]
    thresholds: dict[str, str] = Field(default_factory=dict)
    sources: list[SourceDocument]


class CompareResponse(BaseModel):
    """Response model for multi-jurisdiction comparison."""

    topic: str
    comparisons: list[JurisdictionComparison]
    synthesis: str = Field(description="Overall analysis highlighting key differences and similarities")
    processing_time_ms: int
    risk_level: str | None = None


class DocumentInfo(BaseModel):
    """Metadata about an indexed document."""

    title: str
    body: str
    country: str
    category: str
    year: int
    chunk_count: int


class HealthResponse(BaseModel):
    """Health check response."""

    status: str
    documents_indexed: int
    model: str
    vector_db: str
    environment: str
