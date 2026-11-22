"""Regulatory document sources for ingestion pipeline.

Sources are organized by jurisdiction and prioritized by authority level:
1. Primary legislation (Acts of Parliament)
2. Regulations and directives (Central Bank, FIC)
3. Guidance notes and circulars (Regulator-issued guidance)
4. International standards (FATF)
5. Regional body reports (GIABA, ESAAMLG)

URL Strategy:
- CBN (Nigeria): Blocks automated downloads - stored as local PDFs with OCR text
- FATF: Blocks cloud IPs - stored as local PDFs
- Kenya FRC: SSL certificate issues - loader handles with verify=False
- Ghana BoG, South Africa FIC: Stable WordPress URLs, downloaded at runtime
- All local PDFs stored in backend/data/pdfs/

Last verified: March 2026.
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
    doc_type: str  # "pdf", "html", or "text"


REGULATORY_DOCS: list[RegulatoryDoc] = [
    # ═══════════════════════════════════════════════════════════════════════
    # INTERNATIONAL - FATF (stored locally, FATF blocks automated access)
    # ═══════════════════════════════════════════════════════════════════════
    {
        "title": "FATF 40 Recommendations (Updated October 2025)",
        "country": "International",
        "body": "FATF",
        "url": "local://backend/data/pdfs/fatf_recommendations_2023.pdf",
        "category": "AML/CFT Standards",
        "year": 2025,
        "doc_type": "pdf",
    },
    {
        "title": "FATF Guidance on Risk-Based Approach for the Banking Sector",
        "country": "International",
        "body": "FATF",
        "url": "local://backend/data/pdfs/fatf_risk_based_approach_2014.pdf",
        "category": "AML/CFT Standards",
        "year": 2014,
        "doc_type": "pdf",
    },
    {
        "title": "FATF Updated Guidance for a Risk-Based Approach to Virtual Assets and VASPs",
        "country": "International",
        "body": "FATF",
        "url": "local://backend/data/pdfs/fatf_vasp_guidance_2021.pdf",
        "category": "Virtual Assets / AML",
        "year": 2021,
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
    # ═══════════════════════════════════════════════════════════════════════
    # NIGERIA - Primary legislation & CBN regulations
    # CBN blocks all automated access (403) - local PDFs + OCR for scanned
    # ═══════════════════════════════════════════════════════════════════════
    #
    # --- Primary Legislation ---
    {
        "title": "Money Laundering (Prevention and Prohibition) Act 2022",
        "country": "Nigeria",
        "body": "Federal Government of Nigeria",
        "url": "https://placng.org/i/wp-content/uploads/2022/05/Money-Laundering-Prevention-and-Prohibition-Act-2022.pdf",
        "category": "AML Legislation",
        "year": 2022,
        "doc_type": "pdf",
    },
    {
        "title": "Banks and Other Financial Institutions Act (BOFIA) 2020",
        "country": "Nigeria",
        "body": "Federal Government of Nigeria",
        "url": "local://backend/data/pdfs/bofia_2020.pdf",
        "category": "Banking Legislation",
        "year": 2020,
        "doc_type": "pdf",
    },
    #
    # --- CBN Regulations & Guidance ---
    {
        "title": "CBN AML/CFT/CPF Regulations 2022",
        "country": "Nigeria",
        "body": "Central Bank of Nigeria",
        "url": "local://backend/data/pdfs/cbn_aml_cft_regulations_2022.pdf",
        "category": "AML/CFT Regulations",
        "year": 2022,
        "doc_type": "pdf",
    },
    {
        "title": "CBN Customer Due Diligence (CDD) Regulations 2023",
        "country": "Nigeria",
        "body": "Central Bank of Nigeria",
        "url": "local://backend/data/pdfs/cbn_cdd_regulations_2023.pdf",
        "category": "KYC/CDD Regulations",
        "year": 2023,
        "doc_type": "pdf",
    },
    {
        "title": "CBN Guidance Notes on Politically Exposed Persons (PEPs) 2023",
        "country": "Nigeria",
        "body": "Central Bank of Nigeria",
        "url": "local://backend/data/pdfs/cbn_pep_guidance_2023.pdf",
        "category": "KYC/PEP Guidance",
        "year": 2023,
        "doc_type": "pdf",
    },
    # ═══════════════════════════════════════════════════════════════════════
    # GHANA - Parliament, Bank of Ghana, Financial Intelligence Centre
    # BoG uses stable WordPress URLs - downloaded at runtime
    # ═══════════════════════════════════════════════════════════════════════
    #
    # --- Primary Legislation ---
    {
        "title": "Anti-Money Laundering Act 2020 (Act 1044)",
        "country": "Ghana",
        "body": "Parliament of Ghana",
        "url": "local://backend/data/pdfs/ghana_aml_act_1044.pdf",
        "category": "AML Legislation",
        "year": 2020,
        "doc_type": "pdf",
    },
    #
    # --- BoG / FIC Regulations & Guidelines ---
    {
        "title": "Bank of Ghana Revised AML/CFT Guideline (Amended)",
        "country": "Ghana",
        "body": "Bank of Ghana",
        "url": "https://www.bog.gov.gh/wp-content/uploads/2019/09/Revised-AML-CFT-Guideline-AS-AMENDED-Final.pdf",
        "category": "AML/CFT Guidelines",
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
    {
        "title": "Ghana Securities and Exchange Commission AML/CFT/CPF Guidelines",
        "country": "Ghana",
        "body": "Securities and Exchange Commission, Ghana",
        "url": "https://sec.gov.gh/wp-content/uploads/Anti-Money-Laundering/AML_CFT_CPF_GUIDELINES_1123.pdf",
        "category": "AML/CFT Guidelines",
        "year": 2023,
        "doc_type": "pdf",
    },
    # ═══════════════════════════════════════════════════════════════════════
    # KENYA - Parliament, CBK, Financial Reporting Centre
    # Kenya FRC has SSL cert issues - loader handles with verify=False
    # Kenya is on the FATF grey list (as of Feb 2026)
    # ═══════════════════════════════════════════════════════════════════════
    #
    # --- Primary Legislation ---
    {
        "title": "Proceeds of Crime and Anti-Money Laundering Act (POCAMLA) 2009 (Revised 2022)",
        "country": "Kenya",
        "body": "Parliament of Kenya",
        "url": "local://backend/data/pdfs/kenya_pocamla_2009.pdf",
        "category": "AML Legislation",
        "year": 2022,
        "doc_type": "pdf",
    },
    #
    # --- CBK Guidance ---
    {
        "title": "CBK Guidance Note on ML/TF Risk Assessment for Banks",
        "country": "Kenya",
        "body": "Central Bank of Kenya",
        "url": "https://www.centralbank.go.ke/uploads/banking_circulars/326675128_Guidance%20Note%20on%20ML-TF%20Risk%20Assessment.pdf",
        "category": "AML/CFT Risk Assessment",
        "year": 2022,
        "doc_type": "pdf",
    },
    # ═══════════════════════════════════════════════════════════════════════
    # SOUTH AFRICA - FIC, SARB Prudential Authority
    # FIC uses stable WordPress URLs - downloaded at runtime
    # South Africa removed from FATF grey list October 2025
    # ═══════════════════════════════════════════════════════════════════════
    #
    # --- Primary Legislation ---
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
        "title": "FIC Act Consolidated Booklet 2024 Edition",
        "country": "South Africa",
        "body": "Financial Intelligence Centre",
        "url": "https://www.fic.gov.za/wp-content/uploads/2024/05/2024.3-GN-FIC-Act-booklet.pdf",
        "category": "AML/CFT Legislation",
        "year": 2024,
        "doc_type": "pdf",
    },
    #
    # --- FIC Guidance Notes ---
    {
        "title": "FIC Guidance Note 4B - Suspicious and Unusual Transaction Reporting",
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
        "category": "Compliance Guide",
        "year": 2022,
        "doc_type": "pdf",
    },
    {
        "title": "FIC Guidance Note 7A - Risk Management and Compliance Programme (2025)",
        "country": "South Africa",
        "body": "Financial Intelligence Centre",
        "url": "https://www.fic.gov.za/wp-content/uploads/2025/02/2025.2-GN-implementation-of-fic-act.pdf",
        "category": "Risk Management / Compliance",
        "year": 2025,
        "doc_type": "pdf",
    },
    #
    # --- SARB Prudential Authority ---
    {
        "title": "SARB Prudential Authority AML/CFT/CPF Communication 1 of 2025 - Banks",
        "country": "South Africa",
        "body": "South African Reserve Bank",
        "url": "https://www.resbank.co.za/content/dam/sarb/publications/prudential-authority/pa-public-awareness/financial-sector-awareness/2025/AML_CFT_CPF%20Communication%201%20of%202025%20-%20Banks.pdf",
        "category": "AML/CFT Supervisory Communication",
        "year": 2025,
        "doc_type": "pdf",
    },
    # ═══════════════════════════════════════════════════════════════════════
    # REGIONAL - FATF-Style Regional Bodies (FSRBs)
    # These provide Mutual Evaluation Reports - the gold standard for
    # assessing a country's AML/CFT compliance
    # ═══════════════════════════════════════════════════════════════════════
    {
        "title": "ESAAMLG Mutual Evaluation Report - Kenya (September 2022)",
        "country": "Kenya",
        "body": "ESAAMLG",
        "url": "https://www.esaamlg.org/reports/MER%20of%20Kenya-%20September%202022.pdf",
        "category": "Mutual Evaluation Report",
        "year": 2022,
        "doc_type": "pdf",
    },
]
