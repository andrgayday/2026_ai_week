from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

CriterionTarget = Literal["material", "batch", "schedule", "document", "project", "other"]
CriterionText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class CriterionDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: CriterionTarget
    requirement: CriterionText
    source_quote: CriterionText


class Criterion(CriterionDraft):
    id: str


class ProjectStatementDraft(BaseModel):
    text: CriterionText
    source_quote: CriterionText


class ProjectStatement(ProjectStatementDraft):
    id: str


@dataclass(frozen=True, slots=True)
class CriteriaExtraction:
    drafts: list[CriterionDraft]
    goals: list[ProjectStatementDraft]
    tasks: list[ProjectStatementDraft]
    omitted_count: int = 0


class CriteriaList(BaseModel):
    criteria: list[Criterion]
    goals: list[ProjectStatement] = Field(default_factory=list)
    tasks: list[ProjectStatement] = Field(default_factory=list)
    omitted_count: int = Field(default=0, ge=0)
