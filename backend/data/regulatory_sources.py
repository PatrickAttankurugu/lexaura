"""Regulatory document sources for ingestion pipeline."""

from typing import TypedDict


class RegulatoryDoc(TypedDict):
    """Type definition for a regulatory document source."""

    title: str
    country: str
    body: str
    url: str
    category: str
    year: int


REGULATORY_DOCS: list[RegulatoryDoc] = [
    {
        "title": "FATF Recommendations 2023",
        "country": "International",
        "body": "FATF",
        "url": "https://www.fatf-gafi.org/content/dam/fatf-gafi/recommendations/FATF%20Recommendations%202012.pdf.coredownload.inline.pdf",
        "category": "AML/CFT Standards",
        "year": 2023,
    },
    {
        "title": "CBN AML/CFT/CPF Risk-Based Supervision Framework",
        "country": "Nigeria",
        "body": "Central Bank of Nigeria",
        "url": "https://www.cbn.gov.ng/Out/2023/BSD/CBN%20AML%20CFT%20CPF%20Risk-Based%20Supervision%20Framework%202022.pdf",
        "category": "AML/CFT",
        "year": 2022,
    },
    {
        "title": "CBN Revised AML/CFT Regulations 2022",
        "country": "Nigeria",
        "body": "Central Bank of Nigeria",
        "url": "https://www.cbn.gov.ng/Out/2022/CCD/CBN%20AML%20CFT%20Regulations%202022.pdf",
        "category": "AML/CFT Regulations",
        "year": 2022,
    },
    {
        "title": "Bank of Ghana Anti-Money Laundering Directive 2018",
        "country": "Ghana",
        "body": "Bank of Ghana",
        "url": "https://www.bog.gov.gh/wp-content/uploads/2019/09/Anti-Money-Laundering-Directive-2018.pdf",
        "category": "AML Directive",
        "year": 2018,
    },
    {
        "title": "FATF Guidance on Digital Identity",
        "country": "International",
        "body": "FATF",
        "url": "https://www.fatf-gafi.org/content/dam/fatf-gafi/guidance/Digital-Identity-Guidance.pdf.coredownload.inline.pdf",
        "category": "Digital Identity / KYC",
        "year": 2023,
    },
]

LAWS_AFRICA_DOCS: list[dict] = [
    {
        "title": "Money Laundering (Prevention and Prohibition) Act 2022",
        "country": "Nigeria",
        "body": "Federal Government of Nigeria",
        "country_code": "ng",
        "category": "AML Legislation",
        "year": 2022,
    },
    {
        "title": "Banks and Other Financial Institutions Act 2020",
        "country": "Nigeria",
        "body": "Federal Government of Nigeria",
        "country_code": "ng",
        "category": "Banking Legislation",
        "year": 2020,
    },
    {
        "title": "Anti-Money Laundering Act 2008 (Act 749)",
        "country": "Ghana",
        "body": "Parliament of Ghana",
        "country_code": "gh",
        "category": "AML Legislation",
        "year": 2008,
    },
    {
        "title": "Proceeds of Crime and Anti-Money Laundering Act",
        "country": "Kenya",
        "body": "Parliament of Kenya",
        "country_code": "ke",
        "category": "AML Legislation",
        "year": 2009,
    },
    {
        "title": "Financial Intelligence Centre Act",
        "country": "South Africa",
        "body": "Parliament of South Africa",
        "country_code": "za",
        "category": "AML/CFT Legislation",
        "year": 2001,
    },
]
