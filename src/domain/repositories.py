from datetime import datetime
from typing import Protocol

from src.domain.assessment import AssessmentResult
from src.domain.criteria import CriteriaList
from src.domain.materials import MaterialComparison
from src.domain.records import (
    BroadcastReviewRecord,
    BroadcastReviewSummary,
    MaterialCheckRecord,
    MonthlyPlanRow,
    RequirementsRecord,
    RequirementsSummary,
)


class RequirementsRepository(Protocol):
    async def list_records(self) -> list[RequirementsSummary]: ...
    async def get(self, record_id: int) -> RequirementsRecord | None: ...
    async def add(
        self,
        name: str,
        year: int,
        source_text: str,
        contents: CriteriaList,
        monthly_plan: list[MonthlyPlanRow],
    ) -> RequirementsRecord: ...


class BroadcastReviewRepository(Protocol):
    async def list_records(self) -> list[BroadcastReviewSummary]: ...
    async def get(self, record_id: int) -> BroadcastReviewRecord | None: ...
    async def add(
        self,
        requirements: RequirementsSummary,
        name: str,
        source_text: str,
        result: AssessmentResult,
    ) -> BroadcastReviewRecord: ...


class MaterialCheckRepository(Protocol):
    async def list_checks(self, review_id: int) -> list[MaterialCheckRecord]: ...

    async def save(
        self, review_id: int, material_id: str, video_name: str, comparison: MaterialComparison
    ) -> MaterialCheckRecord: ...

    async def reset(self, review_id: int, material_id: str, checked_at: datetime) -> bool: ...
