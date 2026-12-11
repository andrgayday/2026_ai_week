from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field

from src.domain.assessment import AssessmentResult, ReportMaterial
from src.domain.criteria import CriteriaList
from src.domain.materials import MaterialComparison

ProjectYear = Annotated[int, Field(ge=1900, le=9999)]
MaterialCount = Annotated[int, Field(ge=0)]


class MonthlyPlanRow(BaseModel):
    month: Annotated[int, Field(ge=1, le=12)]
    expanded: MaterialCount
    news: MaterialCount
    rubrics: MaterialCount
    total: MaterialCount


class RequirementsSummary(BaseModel):
    id: int
    name: str
    year: ProjectYear
    created_at: datetime


class RequirementsRecord(RequirementsSummary):
    source_text: str
    contents: CriteriaList
    monthly_plan: list[MonthlyPlanRow]


class BroadcastReviewSummary(BaseModel):
    id: int
    name: str
    requirements: RequirementsSummary
    created_at: datetime
    material_count: MaterialCount


class BroadcastReviewRecord(BroadcastReviewSummary):
    source_text: str
    result: AssessmentResult


class MaterialCheckRecord(BaseModel):
    material_id: str
    video_name: str
    checked_at: datetime
    comparison: MaterialComparison


class MaterialTableRow(BaseModel):
    cells: list[str]
    span: int = 1
    material: ReportMaterial | None = None
    check: MaterialCheckRecord | None = None


class MaterialTable(BaseModel):
    headers: list[str]
    rows: list[MaterialTableRow]


class MaterialReviewPage(BroadcastReviewSummary):
    tables: list[MaterialTable]
