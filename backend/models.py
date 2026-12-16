"""Pydantic request and response models for the API."""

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
    top_k: int = Field(default=5, ge=1, le=20, description="Number of passages to retrieve")
    include_trace: bool = Field(
        default=False,
        description="Include the retrieval trace (fusion ranks, rerank scores, timings)",
    )
    include_full_context: bool = Field(
        default=False,
        description="Include the complete retrieved passage text on each source",
    )


class SessionQueryRequest(BaseModel):
    """A question about the documents uploaded to one session."""

    question: str = Field(..., min_length=1, max_length=500, description="The question")
    top_k: int = Field(default=5, ge=1, le=20, description="Number of passages to retrieve")
    include_trace: bool = Field(default=False, description="Include the retrieval trace")


class UploadedDocumentInfo(BaseModel):
    """One file in an upload session."""

    doc_id: str
    filename: str
    kind: str = Field(description="pdf, docx or text")
    pages: int | None = None
    chunks: int
    size_bytes: int


class SessionResponse(BaseModel):
    """An upload session: its documents, size and limits."""

    session_id: str
    expires_in_s: int
    documents: list[UploadedDocumentInfo]
    chunks: int
    limits: dict


class SourceDocument(BaseModel):
    """A retrieved passage with its metadata. Its position in the list is its citation number."""

    title: str
    body: str
    country: str
    year: int
    snippet: str
    relevance_score: float = Field(description="Cross-encoder relevance (0-1) when reranked, else fused rank score")
    provenance: str = Field(
        default="official_document",
        description="'official_document' (verbatim regulation), 'synthetic_fallback' (hand-written summary) "
        "or 'user_upload' (a document uploaded in upload mode)",
    )
    page: int | None = Field(default=None, description="Page of the source PDF the passage starts on")
    section: str | None = Field(default=None, description="Nearest structural heading above the passage")
    url: str | None = Field(default=None, description="Public URL of the source document, when it has one")
    full_text: str | None = Field(
        default=None, description="Complete passage text (only when include_full_context=true)"
    )


class ConfidenceBreakdown(BaseModel):
    """Confidence scoring breakdown for answer quality."""

    source_coverage: float = Field(description="Mean relevance of the three best passages (0-1)")
    citation_density: float = Field(description="Density of inline citations in the answer (0-1)")
    jurisdiction_match: float = Field(description="Share of passages from the requested jurisdiction (0-1)")
    overall: float = Field(description="Overall confidence score (0-1)")
    level: str = Field(description="high, medium or low")
    groundedness: float | None = Field(
        default=None, description="Weighted share of answer claims supported by the passages (0-1)"
    )


class ClaimVerdict(BaseModel):
    """Verification verdict for a single claim in an answer."""

    claim: str
    status: str = Field(default="unsupported", description="supported, partial or unsupported")
    verified: bool
    similarity: float = Field(description="Best support similarity to a source passage (0-1)")
    source_index: int | None = Field(default=None, description="Zero-based index into the sources list")
    source_title: str | None = None
    supporting_span: str | None = Field(default=None, description="The source text that supports this claim")
    citations: list[int] = Field(default_factory=list, description="Passage numbers the claim cites (1-based)")
    citation_supported: bool | None = Field(
        default=None, description="Whether a cited passage supports the claim (None when uncited)"
    )
    missing_figures: list[str] = Field(
        default_factory=list, description="Amounts, limits or section numbers not found in any passage"
    )


class GroundingResult(BaseModel):
    """Faithfulness verification of an answer against its retrieved passages."""

    score: float = Field(description="Overall groundedness (0-1)")
    level: str = Field(description="high, medium or low")
    verified_claims: int
    partial_claims: int = 0
    unsupported_claims: int = 0
    total_claims: int
    abstentions: int = Field(default=0, description="Sentences where the answer says the passages do not cover something")
    citation_coverage: float | None = Field(default=None, description="Share of claims carrying a citation")
    citation_precision: float | None = Field(
        default=None, description="Of cited claims, the share whose cited passage supports them"
    )
    claims: list[ClaimVerdict] = Field(default_factory=list)


class CitationSummary(BaseModel):
    """How the answer used its inline citations."""

    total_markers: int = 0
    cited_sources: list[int] = Field(default_factory=list)
    invalid_citations: list[int] = Field(default_factory=list, description="Cited numbers that match no passage")
    uncited_sources: list[int] = Field(default_factory=list)


class Usage(BaseModel):
    """LLM token usage for one answer."""

    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None


class QueryResponse(BaseModel):
    """Response model for regulatory Q&A queries."""

    answer: str
    answer_mode: str = Field(
        default="generated",
        description="generated (LLM), extractive (LLM unavailable, passages quoted) or abstained (nothing relevant found)",
    )
    notice: str | None = Field(default=None, description="Why the answer is not a normal generated one, if so")
    sources: list[SourceDocument]
    category: str
    processing_time_ms: int
    jurisdiction_filter: str
    confidence: ConfidenceBreakdown | None = None
    grounding: GroundingResult | None = None
    citations: CitationSummary | None = None
    follow_up_questions: list[str] = Field(default_factory=list)
    risk_level: str | None = Field(default=None, description="Keyword risk label: low, medium, high, critical")
    timings_ms: dict[str, int] = Field(default_factory=dict, description="Per-stage latency")
    usage: Usage | None = None
    cached: bool = False
    trace: dict | None = Field(default=None, description="Retrieval trace (when include_trace=true)")


class CompareRequest(BaseModel):
    """Request model for multi-jurisdiction comparison."""

    topic: str = Field(..., min_length=1, max_length=500, description="The regulatory topic to compare")
    jurisdictions: list[str] = Field(
        ..., min_length=2, max_length=5, description="Jurisdictions to compare"
    )
    top_k: int = Field(default=3, ge=1, le=10, description="Passages per jurisdiction")


class CompareResponse(BaseModel):
    """Response model for multi-jurisdiction comparison."""

    topic: str
    jurisdictions: list[str]
    synthesis: str = Field(description="The comparison, with [n] citations into the sources list")
    sources: list[SourceDocument] = Field(description="All passages, in citation order")
    sources_by_jurisdiction: dict[str, int] = Field(description="How many passages each jurisdiction contributed")
    grounding: GroundingResult | None = None
    citations: CitationSummary | None = None
    processing_time_ms: int
    risk_level: str | None = None
    usage: Usage | None = None


class DocumentInfo(BaseModel):
    """Metadata about an indexed document."""

    title: str
    body: str
    country: str
    category: str
    year: int
    chunk_count: int
    provenance: str = "official_document"
    url: str | None = None


class CorpusResponse(BaseModel):
    """The indexed corpus."""

    documents: int
    chunks: int
    official_documents: int
    synthetic_documents: int
    items: list[DocumentInfo]


class HealthResponse(BaseModel):
    """Health check response."""

    status: str = Field(description="ok, initializing or degraded")
    documents_indexed: int
    chunks_indexed: int
    model: str
    llm_configured: bool
    vector_db: str
    vector_db_mode: str
    environment: str
    version: str
    ingestion_error: str | None = None
    pipeline: dict = Field(default_factory=dict)
    uploads_enabled: bool = False
