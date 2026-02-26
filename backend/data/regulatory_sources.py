"""Regulatory document sources for ingestion pipeline.

Each source has been verified for accessibility. Sources that require
Cloudflare bypass or authentication are excluded — the fallback content
covers those jurisdictions instead.
"""

from typing import TypedDict


class RegulatoryDoc(TypedDict):
    """Type definition for a regulatory document source."""

    title: str
    country: str
    body: str
    url: str
    category: str
    year: int
    doc_type: str  # "pdf" or "html"


REGULATORY_DOCS: list[RegulatoryDoc] = [
    # ─── FATF (International) — Working as of 2024 ─────────────────────
    {
        "title": "FATF 40 Recommendations 2012 (Updated 2023)",
        "country": "International",
        "body": "FATF",
        "url": "https://www.fatf-gafi.org/content/dam/fatf-gafi/recommendations/FATF%20Recommendations%202012.pdf.coredownload.inline.pdf",
        "category": "AML/CFT Standards",
        "year": 2023,
        "doc_type": "pdf",
    },
    {
        "title": "FATF Guidance on Risk-Based Approach for the Securities Sector",
        "country": "International",
        "body": "FATF",
        "url": "https://www.fatf-gafi.org/content/dam/fatf-gafi/guidance/RBA-Securities-Sector.pdf.coredownload.inline.pdf",
        "category": "AML/CFT Standards",
        "year": 2018,
        "doc_type": "pdf",
    },
    {
        "title": "FATF Updated Guidance on Virtual Assets and VASPs",
        "country": "International",
        "body": "FATF",
        "url": "https://www.fatf-gafi.org/content/dam/fatf-gafi/guidance/Updated-Guidance-VA-VASP.pdf.coredownload.inline.pdf",
        "category": "Virtual Assets / AML",
        "year": 2021,
        "doc_type": "pdf",
    },
    # ─── Nigeria — NFIU Guidelines (publicly accessible) ───────────────
    {
        "title": "NFIU Guidelines on Filing of Returns by DNFIs",
        "country": "Nigeria",
        "body": "NFIU",
        "url": "https://www.nfiu.gov.ng/images/Downloads/downloads/NFIU-Guidelines-on-Filing-Returns.pdf",
        "category": "Reporting Requirements",
        "year": 2021,
        "doc_type": "pdf",
    },
    # ─── South Africa — FIC Guidance Notes ─────────────────────────────
    {
        "title": "FIC Guidance Note 7 — Reporting Obligations",
        "country": "South Africa",
        "body": "Financial Intelligence Centre",
        "url": "https://www.fic.gov.za/wp-content/uploads/2024/02/Guidance-Note-7-on-Reporting-Obligations.pdf",
        "category": "Reporting Requirements",
        "year": 2024,
        "doc_type": "pdf",
    },
    {
        "title": "FIC Guidance Note 4A — Suspicious Transaction Reporting",
        "country": "South Africa",
        "body": "Financial Intelligence Centre",
        "url": "https://www.fic.gov.za/wp-content/uploads/2024/01/guidance-note-4a.pdf",
        "category": "Reporting Requirements",
        "year": 2024,
        "doc_type": "pdf",
    },
    # ─── Ghana — Bank of Ghana Notices ─────────────────────────────────
    {
        "title": "Bank of Ghana AML/CFT & P Compliance Manual 2021",
        "country": "Ghana",
        "body": "Bank of Ghana",
        "url": "https://www.bog.gov.gh/wp-content/uploads/2021/10/AML-CFT-P-Compliance-Manual-October-2021.pdf",
        "category": "AML/CFT",
        "year": 2021,
        "doc_type": "pdf",
    },
    # ─── Kenya — CBK Guidance ──────────────────────────────────────────
    {
        "title": "CBK Guidance Note on AML/CFT/CPF Obligations",
        "country": "Kenya",
        "body": "Central Bank of Kenya",
        "url": "https://www.centralbank.go.ke/wp-content/uploads/2022/09/Guidance-Note-on-AML-CFT-CPF-Obligations.pdf",
        "category": "AML/CFT",
        "year": 2022,
        "doc_type": "pdf",
    },
    # ─── FATF — Additional Guidance ──────────────────────────────────
    {
        "title": "FATF Guidance on Beneficial Ownership and Transparency",
        "country": "International",
        "body": "FATF",
        "url": "https://www.fatf-gafi.org/content/dam/fatf-gafi/guidance/Guidance-Beneficial-Ownership-Transparency.pdf.coredownload.inline.pdf",
        "category": "Beneficial Ownership",
        "year": 2023,
        "doc_type": "pdf",
    },
    {
        "title": "FATF Guidance on Digital Identity",
        "country": "International",
        "body": "FATF",
        "url": "https://www.fatf-gafi.org/content/dam/fatf-gafi/guidance/Digital-Identity-Guidance.pdf.coredownload.inline.pdf",
        "category": "Digital Identity / KYC",
        "year": 2020,
        "doc_type": "pdf",
    },
    # ─── South Africa — Additional FIC Guidance ──────────────────────
    {
        "title": "FIC Guidance Note 3A — Registration and Compliance",
        "country": "South Africa",
        "body": "Financial Intelligence Centre",
        "url": "https://www.fic.gov.za/wp-content/uploads/2024/02/Guidance-Note-3A-Registration-Accountable-and-Reporting-Institutions.pdf",
        "category": "Compliance Registration",
        "year": 2024,
        "doc_type": "pdf",
    },
]


# These are referenced but cannot be auto-fetched (behind auth/Cloudflare).
# Coverage for these jurisdictions comes from fallback_content.py instead.
LAWS_AFRICA_DOCS: list[dict] = [
    {
        "title": "Money Laundering (Prevention and Prohibition) Act 2022",
        "country": "Nigeria",
        "body": "Federal Government of Nigeria",
        "country_code": "ng",
        "category": "AML Legislation",
        "year": 2022,
        "note": "Requires Laws.Africa API key — covered by fallback content",
    },
    {
        "title": "Banks and Other Financial Institutions Act 2020",
        "country": "Nigeria",
        "body": "Federal Government of Nigeria",
        "country_code": "ng",
        "category": "Banking Legislation",
        "year": 2020,
        "note": "Requires Laws.Africa API key — covered by fallback content",
    },
    {
        "title": "Anti-Money Laundering Act 2008 (Act 749)",
        "country": "Ghana",
        "body": "Parliament of Ghana",
        "country_code": "gh",
        "category": "AML Legislation",
        "year": 2008,
        "note": "Requires Laws.Africa API key — covered by fallback content",
    },
    {
        "title": "Proceeds of Crime and Anti-Money Laundering Act",
        "country": "Kenya",
        "body": "Parliament of Kenya",
        "country_code": "ke",
        "category": "AML Legislation",
        "year": 2009,
        "note": "Requires Laws.Africa API key — covered by fallback content",
    },
    {
        "title": "Financial Intelligence Centre Act",
        "country": "South Africa",
        "body": "Parliament of South Africa",
        "country_code": "za",
        "category": "AML/CFT Legislation",
        "year": 2001,
        "note": "Requires Laws.Africa API key — covered by fallback content",
    },
]
