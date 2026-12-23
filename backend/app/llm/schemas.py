"""What the models must return. Pydantic checks the ranges; Python adds the total."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ScoreOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skills: int = Field(ge=0, le=50)
    experience: int = Field(ge=0, le=20)
    role: int = Field(ge=0, le=20)
    matched_skills: list[str]  # Python trims these lists; a long list is not an error
    missing_skills: list[str]
    reason: str = Field(min_length=1, max_length=400)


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
        "skills": {"type": "integer"},
        "experience": {"type": "integer"},
        "role": {"type": "integer"},
        "matched_skills": _STRINGS,
        "missing_skills": _STRINGS,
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
