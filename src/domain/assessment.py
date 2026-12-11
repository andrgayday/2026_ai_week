from typing import Literal

from pydantic import BaseModel, ConfigDict

from src.domain.criteria import CriterionText

AssessmentStatus = Literal["match", "mismatch", "insufficient"]
MaterialStatus = Literal["match", "mismatch", "theme_unconfirmed", "partial", "insufficient"]
CheckKind = Literal["duration", "theme"]


class ReportMaterial(BaseModel):
    id: str
    number: str
    description: str
    broadcast_date: str = ""
    duration: str = ""
    duration_seconds: int | None = None
    evidence: str


class AssessmentCheckFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["theme"]
    status: AssessmentStatus
    reason: CriterionText
    reference_ids: list[str]
    evidence: str = ""


class AssessmentFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material_id: str
    checks: list[AssessmentCheckFinding]


class AssessmentReference(BaseModel):
    id: str
    text: str


class AssessmentCheck(BaseModel):
    kind: CheckKind
    status: AssessmentStatus
    reason: CriterionText
    references: list[AssessmentReference]
    evidence: str = ""


class AssessmentRow(BaseModel):
    material: ReportMaterial
    status: MaterialStatus
    reason: CriterionText
    references: list[AssessmentReference]
    checks: list[AssessmentCheck]


class AssessmentResult(BaseModel):
    rows: list[AssessmentRow]
    omitted_criteria_count: int
