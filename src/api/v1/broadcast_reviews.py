from typing import Annotated

from dishka.integrations.fastapi import FromDishka, inject
from fastapi import APIRouter, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field

from src.api.errors import MODEL_ERROR_RESPONSES
from src.api.v1.assessment import parse_assessment_materials
from src.api.v1.schemas import DocumentText, RecordName
from src.domain.records import BroadcastReviewRecord, BroadcastReviewSummary
from src.domain.repositories import BroadcastReviewRepository, RequirementsRepository
from src.domain.services.assessment import AssessmentService

router = APIRouter(prefix="/broadcast-reviews", tags=["broadcast reviews"])


class BroadcastReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: RecordName
    requirements_id: Annotated[int, Field(ge=1)]
    text: DocumentText


@router.get("", summary="Получить сохранённые проверки эфирных записок")
@inject
async def list_broadcast_reviews(
    repository: FromDishka[BroadcastReviewRepository],
) -> list[BroadcastReviewSummary]:
    return await repository.list_records()


@router.get("/{record_id}", summary="Открыть результат проверки эфирной записки")
@inject
async def get_broadcast_review(
    record_id: Annotated[int, Path(ge=1)],
    repository: FromDishka[BroadcastReviewRepository],
) -> BroadcastReviewRecord:
    record = await repository.get(record_id)
    if record is None:
        raise HTTPException(404, "Проверка эфирной записки не найдена.")
    return record


@router.post(
    "",
    status_code=201,
    summary="Проверить эфирную записку по сохранённым требованиям и записать результат",
    responses=MODEL_ERROR_RESPONSES,
)
@inject
async def add_broadcast_review(
    payload: BroadcastReviewInput,
    service: FromDishka[AssessmentService],
    requirements: FromDishka[RequirementsRepository],
    repository: FromDishka[BroadcastReviewRepository],
) -> BroadcastReviewRecord:
    project = await requirements.get(payload.requirements_id)
    if project is None:
        raise HTTPException(404, "Выбранный набор требований не найден.")
    materials = parse_assessment_materials(payload.text)
    result = await service.assess(project.contents, materials)
    return await repository.add(project, payload.name, payload.text, result)
