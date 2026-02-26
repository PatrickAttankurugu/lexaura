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


class SourceDocument(BaseModel):
    """A retrieved source document with metadata."""

    title: str
    body: str
    country: str
    year: int
    snippet: str
    relevance_score: float


class QueryResponse(BaseModel):
    """Response model for regulatory Q&A queries."""

    answer: str
    sources: list[SourceDocument]
    category: str
    processing_time_ms: int
    jurisdiction_filter: str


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
