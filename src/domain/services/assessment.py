from collections import Counter

from src.domain.assessment import (
    AssessmentCheck,
    AssessmentCheckFinding,
    AssessmentFinding,
    AssessmentReference,
    AssessmentResult,
    AssessmentRow,
    MaterialStatus,
    ReportMaterial,
)
from src.domain.criteria import CriteriaList
from src.domain.duration import DurationRule, check_duration, duration_rule
from src.domain.interfaces import IAssessmentAgent
from src.domain.theme import theme_check


_MATERIALS_PER_REQUEST = 7


def _known_ids(ids: list[str], allowed: dict[str, AssessmentReference]) -> list[str]:
    known: dict[str, None] = {}
    for identifier in ids:
        key = identifier.strip()
        if key not in allowed:
            key = key.upper()
        if key in allowed:
            known[key] = None
    return list(known)


def _theme_claim(
    finding: AssessmentFinding | None,
    themes: dict[str, AssessmentReference],
) -> AssessmentCheckFinding | None:
    if finding is None or not finding.checks:
        return None
    claims = [
        claim.model_copy(update={"reference_ids": _known_ids(claim.reference_ids, themes)})
        for claim in finding.checks
    ]
    first = claims[0]
    return first if all(claim == first for claim in claims) else None


def _row_status(checks: list[AssessmentCheck]) -> MaterialStatus:
    statuses = {check.status for check in checks}
    if "mismatch" in statuses:
        return "mismatch"
    if any(check.kind == "theme" and check.status == "insufficient" for check in checks):
        return "theme_unconfirmed"
    if "match" in statuses:
        return "partial" if "insufficient" in statuses else "match"
    return "insufficient"


def _assemble_row(
    material: ReportMaterial,
    finding: AssessmentFinding | None,
    themes: dict[str, AssessmentReference],
    duration_rules: list[DurationRule],
) -> AssessmentRow:
    checks = [
        AssessmentCheck(
            kind="duration", status=item.status, reason=item.reason, references=[item.reference]
        )
        for item in check_duration(material, duration_rules)
    ]
    if not checks:
        checks.append(
            AssessmentCheck(
                kind="duration",
                status="insufficient",
                reason="В проекте нет порога хронометража для этого типа материала.",
                references=[],
            )
        )
    checks.append(theme_check(material, _theme_claim(finding, themes), themes))
    references: dict[str, AssessmentReference] = {}
    for check in checks:
        for reference in check.references:
            references.setdefault(reference.id, reference)
    return AssessmentRow(
        material=material,
        status=_row_status(checks),
        reason="\n".join(check.reason for check in checks),
        references=list(references.values()),
        checks=checks,
    )


class AssessmentService:
    def __init__(self, agent: IAssessmentAgent) -> None:
        self._agent = agent

    async def assess(
        self, project: CriteriaList, materials: list[ReportMaterial]
    ) -> AssessmentResult:
        duration_rules = [rule for item in project.criteria if (rule := duration_rule(item))]
        themes_by_id = {
            item.id: AssessmentReference(id=item.id, text=item.text)
            for item in [*project.goals, *project.tasks]
        }
        rows: list[AssessmentRow] = []
        for start in range(0, len(materials), _MATERIALS_PER_REQUEST):
            batch = materials[start : start + _MATERIALS_PER_REQUEST]
            findings = (
                await self._agent.assess(project.goals, project.tasks, batch)
                if themes_by_id
                else []
            )
            counts = Counter(finding.material_id for finding in findings)
            by_id = {
                finding.material_id: finding
                for finding in findings
                if counts[finding.material_id] == 1
            }
            rows.extend(
                _assemble_row(material, by_id.get(material.id), themes_by_id, duration_rules)
                for material in batch
            )
        return AssessmentResult(rows=rows, omitted_criteria_count=project.omitted_count)
