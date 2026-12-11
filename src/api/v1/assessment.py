from typing import Annotated, Self

from dishka.integrations.fastapi import FromDishka, inject
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool

from src.api.errors import MODEL_ERROR_RESPONSES
from src.api.v1.schemas import MAX_DOCUMENT_LENGTH, DocumentText, ErrorResponse
from src.domain.assessment import AssessmentResult, ReportMaterial
from src.domain.criteria import CriteriaList, Criterion
from src.domain.services.assessment import AssessmentService
from src.infrastructure.broadcast_pdf import extract_broadcast_pdf
from src.infrastructure.broadcast_report import read_broadcast_materials
from src.infrastructure.docx import extract_docx_text

router = APIRouter(prefix="/assessment", tags=["assessment"])
_MAX_DOCX_BYTES = 5 * 1024 * 1024
_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_PDF_MIME = "application/pdf"
_MAX_PDF_BYTES = 20 * 1024 * 1024


class AssessmentCriteria(CriteriaList):
    criteria: Annotated[list[Criterion], Field(max_length=60)]

    @model_validator(mode="after")
    def validate_criteria(self) -> Self:
        statements = [*self.goals, *self.tasks]
        if not (self.criteria or statements):
            raise ValueError("Для проверки нужны критерии, цели или задачи проекта.")
        if len(statements) > 40:
            raise ValueError("За одну проверку можно использовать до 40 целей и задач.")
        ids = [item.id for item in self.criteria] + [item.id for item in statements]
        if any(not identifier.strip() or len(identifier) > 40 for identifier in ids):
            raise ValueError("Идентификаторы критериев должны содержать от 1 до 40 символов.")
        if len(ids) != len(set(ids)):
            raise ValueError("Идентификаторы критериев, целей и задач должны быть уникальными.")
        length = sum(len(item.requirement) for item in self.criteria)
        if length + sum(len(item.text) for item in statements) > 18_000:
            raise ValueError("Критерии, цели и задачи суммарно превышают 18 000 символов.")
        return self


class AssessmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    criteria_set: AssessmentCriteria
    text: DocumentText


class AssessmentDocument(BaseModel):
    text: str
    warnings: list[str] | None = None


@router.post(
    "",
    response_model=AssessmentResult,
    summary="Проверить хронометраж и тему каждого видеоматериала",
    responses={
        **MODEL_ERROR_RESPONSES,
        422: {"description": "Справка не содержит распознаваемой таблицы материалов"},
    },
)
@inject
async def assess_document(
    payload: AssessmentRequest, service: FromDishka[AssessmentService]
) -> AssessmentResult:
    return await service.assess(payload.criteria_set, parse_assessment_materials(payload.text))


def parse_assessment_materials(text: str) -> list[ReportMaterial]:
    materials = read_broadcast_materials(text)
    if not materials:
        raise HTTPException(
            422,
            "Не найдены строки видеоматериалов. Загрузите .docx или вставьте таблицу с заголовками.",
        )
    return materials


@router.post(
    "/document",
    response_model=AssessmentDocument,
    summary="Прочитать таблицу эфирной записки из Word или PDF",
    response_model_exclude_none=True,
    responses={
        413: {"model": ErrorResponse, "description": "Превышен размер файла или текста"},
        415: {"model": ErrorResponse, "description": "Ожидается файл .docx или .pdf"},
        422: {"model": ErrorResponse, "description": "Не удалось прочитать документ"},
        503: {"model": ErrorResponse, "description": "Извлечение таблицы из PDF недоступно"},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                _DOCX_MIME: {"schema": {"type": "string", "format": "binary"}},
                _PDF_MIME: {"schema": {"type": "string", "format": "binary"}},
            },
        },
    },
)
async def read_document(request: Request) -> AssessmentDocument:
    content_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if content_type not in (_DOCX_MIME, _PDF_MIME):
        raise HTTPException(415, "Ожидается файл .docx или .pdf.")
    is_pdf = content_type == _PDF_MIME
    limit = _MAX_PDF_BYTES if is_pdf else _MAX_DOCX_BYTES

    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > limit:
            extension = ".pdf" if is_pdf else ".docx"
            raise HTTPException(413, f"Файл {extension} превышает {limit // (1024 * 1024)} МБ.")
        content.extend(chunk)
    warnings = None
    try:
        if is_pdf:
            text, warnings = await run_in_threadpool(extract_broadcast_pdf, bytes(content))
        else:
            text = await run_in_threadpool(extract_docx_text, bytes(content))
    except FileNotFoundError as exc:
        raise HTTPException(503, "Для импорта PDF установите Poppler с утилитой pdftotext.") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not text.strip():
        raise HTTPException(422, "В файле нет текста для обработки.")
    if len(text) > MAX_DOCUMENT_LENGTH:
        raise HTTPException(413, "Текст документа превышает 24 000 символов.")
    return AssessmentDocument(text=text, warnings=warnings)
