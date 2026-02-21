"""Claude API call with streaming support."""

from collections.abc import AsyncGenerator

import anthropic

from backend.config import settings
from backend.generation.prompts import SYSTEM_PROMPT, USER_PROMPT_TEMPLATE
from backend.utils.logger import get_logger

logger = get_logger("generator")

CATEGORY_KEYWORDS = {
    "KYC": ["kyc", "know your customer", "customer due diligence", "cdd", "identification", "verification", "beneficial owner"],
    "AML": ["aml", "anti-money laundering", "money laundering", "laundering", "ml/tf"],
    "Reporting": ["report", "str", "sar", "ctr", "suspicious transaction", "filing", "nfiu", "fic"],
    "Sanctions": ["sanction", "ofac", "un sanctions", "designated persons", "blacklist", "greylist", "grey list"],
    "PEP": ["pep", "politically exposed", "public official"],
    "Digital Identity": ["digital identity", "e-kyc", "biometric", "mobile money", "virtual asset"],
    "Credit Risk": ["credit risk", "capital requirement", "basel", "provisioning"],
    "Penalties": ["penalty", "penalties", "fine", "enforcement", "revocation", "non-compliance"],
}


def classify_query(question: str) -> str:
    """Classify a query into a regulatory category based on keywords."""
    question_lower = question.lower()
    best_category = "General"
    best_count = 0
    for category, keywords in CATEGORY_KEYWORDS.items():
        count = sum(1 for kw in keywords if kw in question_lower)
        if count > best_count:
            best_count = count
            best_category = category
    return best_category


def build_context(sources: list[dict]) -> str:
    """Build context string from retrieved source documents."""
    parts = []
    for i, src in enumerate(sources, 1):
        parts.append(
            f"[Source {i}: {src['source_title']} ({src['country']}, {src['year']})]\n"
            f"{src['text']}\n"
        )
    return "\n---\n".join(parts)


def generate_answer(question: str, sources: list[dict], jurisdiction: str = "all") -> str:
    """Generate a complete answer using Claude (non-streaming)."""
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    context = build_context(sources)
    user_prompt = USER_PROMPT_TEMPLATE.format(
        question=question, jurisdiction=jurisdiction, context=context
    )

    message = client.messages.create(
        model="claude-3-5-haiku-20241022",
        max_tokens=settings.max_tokens,
        temperature=settings.temperature,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_prompt}],
    )
    return message.content[0].text


async def generate_answer_stream(
    question: str, sources: list[dict], jurisdiction: str = "all"
) -> AsyncGenerator[str, None]:
    """Generate a streaming answer using Claude."""
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    context = build_context(sources)
    user_prompt = USER_PROMPT_TEMPLATE.format(
        question=question, jurisdiction=jurisdiction, context=context
    )

    with client.messages.stream(
        model="claude-3-5-haiku-20241022",
        max_tokens=settings.max_tokens,
        temperature=settings.temperature,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_prompt}],
    ) as stream:
        for text in stream.text_stream:
            yield text
