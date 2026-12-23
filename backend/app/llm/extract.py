"""AI extraction for alert emails that the layout parser could not read (task 1.3 fallback).

parsers/ai_fallback.py replaces links with [Ln] tokens and removes email
addresses before this runs, and only accepts tokens that map to real links.
"""

from typing import Any

from app.llm.client import LLMClient
from app.llm.prompts import EXTRACT_SYSTEM, extract_user_prompt
from app.llm.schemas import EXTRACT_SCHEMA, ExtractOutput
from app.parsers.ai_fallback import Extractor


def make_email_extractor(client: LLMClient) -> Extractor:
    """An Extractor for GmailSource. If every provider fails it raises, so the email
    is marked failed and stays in the inbox for the next run."""

    def extract(text: str) -> list[dict[str, Any]]:
        output, _ = client.generate(
            EXTRACT_SYSTEM, extract_user_prompt(text), EXTRACT_SCHEMA, ExtractOutput
        )
        return [job.model_dump() for job in output.jobs]

    return extract
