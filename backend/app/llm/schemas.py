"""What the models must return. Pydantic checks the ranges; Python adds the total."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ScoreOutput(BaseModel):
    """score-v4 (STRATEGY section 4). The AI only reads the posting; Python decides which
    skills the candidate has and works out every point except role."""

    model_config = ConfigDict(extra="forbid")

    mandatory_skills: list[str]  # the job's must-haves; Python trims long lists
    preferred_skills: list[str]  # nice to have
    role: int = Field(ge=0, le=10)  # backend API work like the candidate's
    primary_language: str = Field(max_length=40)
    risks: list[str]  # likely reasons a recruiter rejects the candidate
    reason: str = Field(min_length=1, max_length=400)  # one line: why apply


class ExtractedJob(BaseModel):
    title: str
    company: str
    location: str
    link: str


class ExtractOutput(BaseModel):
    jobs: list[ExtractedJob] = Field(max_length=60)


def _strict(properties: dict[str, Any]) -> dict[str, Any]:
    """JSON schema for Groq strict mode: every field required, no extras."""
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


_STRINGS = {"type": "array", "items": {"type": "string"}}

SCORE_SCHEMA = _strict(
    {
        "mandatory_skills": _STRINGS,
        "preferred_skills": _STRINGS,
        "role": {"type": "integer"},
        "primary_language": {"type": "string"},
        "risks": _STRINGS,
        "reason": {"type": "string"},
    }
)

EXTRACT_SCHEMA = _strict(
    {
        "jobs": {
            "type": "array",
            "items": _strict(
                {
                    "title": {"type": "string"},
                    "company": {"type": "string"},
                    "location": {"type": "string"},
                    "link": {"type": "string"},
                }
            ),
        }
    }
)
