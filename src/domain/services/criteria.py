from src.domain.criteria import CriteriaList, Criterion, ProjectStatement, ProjectStatementDraft
from src.domain.exceptions import ModelUpstreamError
from src.domain.interfaces import ICriteriaExtractor


def _statements(items: list[ProjectStatementDraft], prefix: str) -> list[ProjectStatement]:
    unique: dict[str, ProjectStatementDraft] = {}
    for item in items:
        unique.setdefault(item.text, item)
    return [
        ProjectStatement(id=f"{prefix}{number:03d}", **item.model_dump())
        for number, item in enumerate(unique.values(), 1)
    ]


class CriteriaService:
    def __init__(self, extractor: ICriteriaExtractor) -> None:
        self._extractor = extractor

    async def collect(self, text: str) -> CriteriaList:
        extraction = await self._extractor.extract(text)
        criteria: list[Criterion] = []
        seen: set[tuple[str, str]] = set()
        for draft in extraction.drafts:
            key = (draft.target, draft.requirement)
            if key not in seen:
                criteria.append(Criterion(id=f"C{len(criteria) + 1:03d}", **draft.model_dump()))
                seen.add(key)
        if not (criteria or extraction.goals or extraction.tasks) and extraction.omitted_count:
            raise ModelUpstreamError(
                "Модель нашла пункты, но указала неверные фрагменты документа. "
                "Попробуйте извлечь их из более короткого раздела."
            )
        return CriteriaList(
            criteria=criteria,
            goals=_statements(extraction.goals, "G"),
            tasks=_statements(extraction.tasks, "T"),
            omitted_count=extraction.omitted_count,
        )
