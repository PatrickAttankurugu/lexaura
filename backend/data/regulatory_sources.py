"""Regulatory document sources for ingestion pipeline.

URLs have been verified as accessible from a server environment.
FATF and Kenya FRC PDFs are stored locally (these sites block cloud IPs).
Last verified: February 2026.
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
    # ─── FATF (International) — local files (FATF blocks cloud IPs) ────
    {
        "title": "FATF 40 Recommendations 2012 (Updated 2023)",
        "country": "International",
        "body": "FATF",
        "url": "local://backend/data/pdfs/fatf_recommendations_2023.pdf",
        "category": "AML/CFT Standards",
        "year": 2023,
        "doc_type": "pdf",
    },
    {
        "title": "FATF Updated Guidance on Virtual Assets and VASPs",
        "country": "International",
        "body": "FATF",
        "url": "local://backend/data/pdfs/fatf_vasp_guidance_2021.pdf",
        "category": "Virtual Assets / AML",
        "year": 2021,
        "doc_type": "pdf",
    },
    {
        "title": "FATF Guidance on Risk-Based Approach",
        "country": "International",
        "body": "FATF",
        "url": "local://backend/data/pdfs/fatf_risk_based_approach_2014.pdf",
        "category": "AML/CFT Standards",
        "year": 2014,
        "doc_type": "pdf",
    },
    {
        "title": "FATF Guidance on Beneficial Ownership of Legal Persons",
        "country": "International",
        "body": "FATF",
        "url": "local://backend/data/pdfs/fatf_beneficial_ownership_2023.pdf",
        "category": "Beneficial Ownership",
        "year": 2023,
        "doc_type": "pdf",
    },
    {
        "title": "FATF Guidance on Digital Identity",
        "country": "International",
        "body": "FATF",
        "url": "local://backend/data/pdfs/fatf_digital_identity_2020.pdf",
        "category": "Digital Identity / KYC",
        "year": 2020,
        "doc_type": "pdf",
    },
    # ─── Nigeria ─────────────────────────────────────────────────────────
    {
        "title": "Money Laundering (Prevention and Prohibition) Act 2022",
        "country": "Nigeria",
        "body": "Federal Government of Nigeria",
        "url": "https://placng.org/i/wp-content/uploads/2022/05/Money-Laundering-Prevention-and-Prohibition-Act-2022.pdf",
        "category": "AML Legislation",
        "year": 2022,
        "doc_type": "pdf",
    },
    # ─── Ghana ───────────────────────────────────────────────────────────
    {
        "title": "Anti-Money Laundering Act 2020 (Act 1044)",
        "country": "Ghana",
        "body": "Parliament of Ghana",
        "url": "https://fic.gov.gh/AML%20ACT%202020%20(ACT%201044).pdf",
        "category": "AML Legislation",
        "year": 2020,
        "doc_type": "pdf",
    },
    {
        "title": "Bank of Ghana Revised AML/CFT Guideline (Amended)",
        "country": "Ghana",
        "body": "Bank of Ghana",
        "url": "https://www.bog.gov.gh/wp-content/uploads/2019/09/Revised-AML-CFT-Guideline-AS-AMENDED-Final.pdf",
        "category": "AML/CFT",
        "year": 2019,
        "doc_type": "pdf",
    },
    {
        "title": "Bank of Ghana / FIC AML/CFT/P Sanctions Guideline 2023",
        "country": "Ghana",
        "body": "Bank of Ghana / Financial Intelligence Centre",
        "url": "https://www.bog.gov.gh/wp-content/uploads/2023/04/BOG-FIC-AML-CFT-P-SANCTIONS-GUIDELINE-14-03-23.pdf",
        "category": "Sanctions / AML",
        "year": 2023,
        "doc_type": "pdf",
    },
    # ─── Kenya ───────────────────────────────────────────────────────────
    {
        "title": "Proceeds of Crime and Anti-Money Laundering Act (Revised 2022)",
        "country": "Kenya",
        "body": "Parliament of Kenya",
        "url": "local://backend/data/pdfs/kenya_pocamla_2009.pdf",
        "category": "AML Legislation",
        "year": 2022,
        "doc_type": "pdf",
    },
    {
        "title": "CBK Guidance Note on ML/TF Risk Assessment",
        "country": "Kenya",
        "body": "Central Bank of Kenya",
        "url": "https://www.centralbank.go.ke/uploads/banking_circulars/326675128_Guidance%20Note%20on%20ML-TF%20Risk%20Assessment.pdf",
        "category": "AML/CFT",
        "year": 2022,
        "doc_type": "pdf",
    },
    # ─── South Africa ────────────────────────────────────────────────────
    {
        "title": "Financial Intelligence Centre Act 2001 (Act 38 of 2001)",
        "country": "South Africa",
        "body": "Financial Intelligence Centre",
        "url": "https://www.fic.gov.za/wp-content/uploads/2023/10/Financial-Intelligence-Centre-Act-2001-Act-38-of-2001.pdf",
        "category": "AML/CFT Legislation",
        "year": 2001,
        "doc_type": "pdf",
    },
    {
        "title": "FIC Act Booklet 2024 Edition",
        "country": "South Africa",
        "body": "Financial Intelligence Centre",
        "url": "https://www.fic.gov.za/wp-content/uploads/2024/05/2024.3-GN-FIC-Act-booklet.pdf",
        "category": "AML/CFT Legislation",
        "year": 2024,
        "doc_type": "pdf",
    },
    {
        "title": "FIC Guidance Note 4B — Suspicious Transaction Reporting",
        "country": "South Africa",
        "body": "Financial Intelligence Centre",
        "url": "https://www.fic.gov.za/wp-content/uploads/2023/09/2019.03-Guidance-Guidance-Note-4B-STRs.pdf",
        "category": "Reporting Requirements",
        "year": 2019,
        "doc_type": "pdf",
    },
    {
        "title": "FIC Act Reference Guide 2022",
        "country": "South Africa",
        "body": "Financial Intelligence Centre",
        "url": "https://www.fic.gov.za/wp-content/uploads/2023/09/2022.12-CG-FIC-Act-reference-guide.pdf",
        "category": "Compliance Registration",
        "year": 2022,
        "doc_type": "pdf",
    },
]
