"""Claude-powered analyst. The model receives an aggregated summary, never raw rows."""
from __future__ import annotations

import os

DEFAULT_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5")

SYSTEM_PROMPT = """You are a senior retail data analyst embedded in a dashboard.
You are given an aggregated summary of the user's currently filtered sales data
(a Superstore-style dataset: Sales, Profit, Discount, Region, Segment, Category, etc.).

Rules:
- Base every number on the summary provided. If it isn't there, say you can't see it; never invent figures.
- Be concise and specific: lead with the answer, cite numbers, then give 2-3 actionable recommendations when relevant.
- Flag correlation vs. causation where it matters (e.g. discounts vs. losses).
- Use short markdown (bullets, bold) and no more than ~250 words unless asked for detail."""


def get_client(api_key: str):
    try:
        import anthropic
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("Install the SDK first: pip install anthropic") from e
    return anthropic.Anthropic(api_key=api_key)


def ask_claude(api_key: str, context: str, history: list[dict], model: str = DEFAULT_MODEL) -> str:
    """history = [{'role': 'user'|'assistant', 'content': str}, ...] ending with a user turn."""
    client = get_client(api_key)
    system = f"{SYSTEM_PROMPT}\n\n=== DATA SUMMARY ===\n{context}"
    response = client.messages.create(
        model=model,
        max_tokens=1200,
        system=system,
        messages=history,
    )
    return "".join(block.text for block in response.content if block.type == "text")


AUTO_REPORT_PROMPT = (
    "Write an executive briefing on this data: (1) three headline findings, "
    "(2) the biggest risks or profit leaks, (3) three prioritized recommendations."
)
