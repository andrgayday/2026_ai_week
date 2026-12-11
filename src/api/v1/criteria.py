from dishka.integrations.fastapi import FromDishka, inject
from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from src.api.errors import MODEL_ERROR_RESPONSES
from src.api.v1.schemas import DocumentText
from src.domain.criteria import CriteriaList
from src.domain.services.criteria import CriteriaService

router = APIRouter(prefix="/criteria", tags=["criteria"])


class CriteriaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: DocumentText


@router.post(
    "/extract",
    response_model=CriteriaList,
    response_model_exclude_defaults=True,
    summary="Извлечь критерии, цели и задачи из текста или Markdown",
    description="Возвращает три группы пунктов с цитатами из исходного документа.",
    responses=MODEL_ERROR_RESPONSES,
)
@inject
async def extract_criteria(
    payload: CriteriaRequest, service: FromDishka[CriteriaService]
) -> CriteriaList:
    return await service.collect(payload.text)
