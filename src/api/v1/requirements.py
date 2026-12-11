from typing import Annotated

from dishka.integrations.fastapi import FromDishka, inject
from fastapi import APIRouter, HTTPException, Path
from pydantic import BaseModel, ConfigDict

from src.api.errors import MODEL_ERROR_RESPONSES
from src.api.v1.schemas import DocumentText, RecordName
from src.domain.records import ProjectYear, RequirementsRecord, RequirementsSummary
from src.domain.repositories import RequirementsRepository
from src.domain.services.criteria import CriteriaService
from src.infrastructure.monthly_plan import read_monthly_plan

router = APIRouter(prefix="/requirements", tags=["requirements"])


class RequirementsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: RecordName
    year: ProjectYear
    text: DocumentText


@router.get("", summary="Получить сохранённые наборы требований")
@inject
async def list_requirements(
    repository: FromDishka[RequirementsRepository],
) -> list[RequirementsSummary]:
    return await repository.list_records()


@router.get("/{record_id}", summary="Открыть требования и помесячный план проекта")
@inject
async def get_requirements(
    record_id: Annotated[int, Path(ge=1)],
    repository: FromDishka[RequirementsRepository],
) -> RequirementsRecord:
    record = await repository.get(record_id)
    if record is None:
        raise HTTPException(404, "Набор требований не найден.")
    return record


@router.post(
    "",
    status_code=201,
    summary="Извлечь и сохранить требования и помесячный план проекта",
    responses=MODEL_ERROR_RESPONSES,
)
@inject
async def add_requirements(
    payload: RequirementsInput,
    service: FromDishka[CriteriaService],
    repository: FromDishka[RequirementsRepository],
) -> RequirementsRecord:
    try:
        plan = read_monthly_plan(payload.text, payload.year)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    contents = await service.collect(payload.text)
    if not (contents.criteria or contents.goals or contents.tasks or plan):
        raise HTTPException(422, "В тексте не удалось найти требования, цели, задачи или план.")
    return await repository.add(payload.name, payload.year, payload.text, contents, plan)
