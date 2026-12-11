import logging
from pathlib import Path as FilePath
from tempfile import TemporaryDirectory
from typing import Annotated, Self
from urllib.parse import quote

from dishka.integrations.fastapi import FromDishka, inject
from fastapi import APIRouter, HTTPException, Path, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator
from starlette.concurrency import run_in_threadpool

from src.api.errors import MODEL_ERROR_RESPONSES
from src.core.config import Settings
from src.domain.assessment import ReportMaterial
from src.domain.exceptions import MediaDecodeError, ModelTimeout, ModelUnavailable, ModelUpstreamError
from src.domain.interfaces import IMaterialComparisonAgent, IMediaDescriptionAgent, IVideoTranscriber
from src.domain.materials import (
    FrameObservation,
    MaterialComparison,
    MediaDescription,
    SpeechFragment,
    Transcription,
)
from src.domain.records import BroadcastReviewRecord, MaterialCheckRecord, MaterialReviewPage
from src.domain.repositories import BroadcastReviewRepository, MaterialCheckRepository
from src.infrastructure.broadcast_report import material_review_tables
from src.infrastructure.material_workbook import material_workbook

router = APIRouter(prefix="/materials", tags=["materials"])
logger = logging.getLogger(__name__)
ReviewId = Annotated[int, Path(ge=1)]
MaterialId = Annotated[str, Path(min_length=1, max_length=64)]
_COMPARISON_MAX_CHARACTERS = 30_000
_FRAME_MAX_BYTES = 512 * 1024
_DESCRIPTION_MAX_SPEECH_CHARACTERS = 80_000
_XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class ComparisonInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segments: list[SpeechFragment] = Field(max_length=4_000)
    frames: list[FrameObservation] | None = Field(default=None, max_length=720)

    @model_validator(mode="after")
    def validate_sources(self) -> Self:
        if not self.segments and not self.frames:
            raise ValueError("Для сравнения добавьте расшифровку или описания кадров.")
        if self.frames is None and len(self.segments) > 2_000:
            raise ValueError("Для проверки по речи доступно до 2 000 фрагментов.")
        limit = (
            _COMPARISON_MAX_CHARACTERS if self.frames is None else _DESCRIPTION_MAX_SPEECH_CHARACTERS
        )
        if sum(len(item.text) for item in self.segments) > limit:
            formatted_limit = f"{limit:,}".replace(",", " ")
            raise ValueError(f"Для сравнения расшифровка не должна превышать {formatted_limit} символов.")
        return self


class VideoDescriptionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    frames: list[FrameObservation] = Field(min_length=1, max_length=720)
    segments: list[SpeechFragment] = Field(default_factory=list, max_length=4_000)

    @model_validator(mode="after")
    def limit_text(self) -> Self:
        if sum(len(item.text) for item in self.segments) > _DESCRIPTION_MAX_SPEECH_CHARACTERS:
            raise ValueError("Для описания видео расшифровка должна быть не длиннее 80 000 символов.")
        return self


class MaterialCheckInput(ComparisonInput):
    frames: list[FrameObservation] = Field(max_length=720)
    video_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


async def _get_review(
    repository: BroadcastReviewRepository, review_id: int
) -> BroadcastReviewRecord:
    record = await repository.get(review_id)
    if record is None:
        raise HTTPException(404, "Эфирная записка не найдена.")
    return record


async def _get_material(
    repository: BroadcastReviewRepository, review_id: int, material_id: str
) -> ReportMaterial:
    record = await _get_review(repository, review_id)
    return _find_material(record, material_id)


def _find_material(record: BroadcastReviewRecord, material_id: str) -> ReportMaterial:
    for row in record.result.rows:
        if row.material.id == material_id:
            return row.material
    raise HTTPException(404, "В выбранной эфирной записке нет такого сюжета.")


async def _load_material_review(
    review_id: int,
    reviews: BroadcastReviewRepository,
    checks: MaterialCheckRepository,
) -> MaterialReviewPage:
    record = await _get_review(reviews, review_id)
    saved = await checks.list_checks(review_id)
    tables = material_review_tables(
        record.source_text, [row.material for row in record.result.rows], saved
    )
    return MaterialReviewPage(**record.model_dump(exclude={"source_text", "result"}), tables=tables)


@router.get("/{review_id}", summary="Получить таблицу записки и сохранённые результаты проверки видео")
@inject
async def get_material_review(
    review_id: ReviewId,
    reviews: FromDishka[BroadcastReviewRepository],
    checks: FromDishka[MaterialCheckRepository],
) -> MaterialReviewPage:
    return await _load_material_review(review_id, reviews, checks)


@router.get(
    "/{review_id}/export.xlsx",
    summary="Выгрузить исходную таблицу записки и результаты проверки видео в Excel",
    response_class=Response,
    responses={200: {"content": {_XLSX_MIME: {"schema": {"type": "string", "format": "binary"}}}}},
)
@inject
async def export_material_review(
    review_id: ReviewId,
    reviews: FromDishka[BroadcastReviewRepository],
    checks: FromDishka[MaterialCheckRepository],
) -> Response:
    page = await _load_material_review(review_id, reviews, checks)
    workbook = await run_in_threadpool(material_workbook, page.tables)
    filename = quote(f"{page.name}.xlsx", safe="")
    return Response(
        workbook,
        media_type=_XLSX_MIME,
        headers={
            "Content-Disposition": (
                f"attachment; filename=material-review-{page.id}.xlsx; filename*=UTF-8''{filename}"
            ),
            "Cache-Control": "no-store",
        },
    )


@router.post(
    "/{review_id}/{material_id}/video-check",
    summary="Проверить видео по записке и сохранить результат для строки",
    responses={**MODEL_ERROR_RESPONSES, 404: {"description": "Записка или сюжет не найдены"}},
)
@inject
async def save_material_check(
    payload: MaterialCheckInput,
    review_id: ReviewId,
    material_id: MaterialId,
    reviews: FromDishka[BroadcastReviewRepository],
    checks: FromDishka[MaterialCheckRepository],
    agent: FromDishka[IMaterialComparisonAgent],
) -> MaterialCheckRecord:
    record = await _get_review(reviews, review_id)
    material = _find_material(record, material_id)
    comparison = await agent.compare(material.description, payload.segments, payload.frames)
    if comparison.status == "mismatch" and payload.frames:
        candidates = [
            row.material
            for row in record.result.rows
            if row.material.id != material.id and row.material.description != material.description
        ]
        if candidates:
            try:
                comparison.suggestion = await agent.suggest_alternative(
                    candidates, payload.segments, payload.frames
                )
            except (ModelTimeout, ModelUnavailable, ModelUpstreamError) as exc:
                logger.warning("Не удалось проверить другие строки записки (%s).", type(exc).__name__)
    return await checks.save(review_id, material_id, payload.video_name, comparison)


@router.delete(
    "/{review_id}/{material_id}/video-check",
    status_code=204,
    summary="Сбросить сохранённую проверку видео для строки",
    responses={
        404: {"description": "Записка или сюжет не найдены"},
        409: {"description": "Для строки уже сохранён более новый результат"},
    },
)
@inject
async def reset_material_check(
    review_id: ReviewId,
    material_id: MaterialId,
    checked_at: AwareDatetime,
    reviews: FromDishka[BroadcastReviewRepository],
    checks: FromDishka[MaterialCheckRepository],
) -> Response:
    await _get_material(reviews, review_id, material_id)
    if not await checks.reset(review_id, material_id, checked_at):
        raise HTTPException(409, "Результат проверки изменился. Обновите страницу, чтобы увидеть его.")
    return Response(status_code=204)


@router.post(
    "/{review_id}/{material_id}/transcription",
    summary="Распознать речь в загруженном видео локально",
    responses={
        404: {"description": "Проверка или сюжет не найдены"},
        413: {"description": "Видео превышает лимит загрузки"},
        415: {"description": "Ожидается видеофайл"},
        422: {"description": "Видео пустое, повреждено или не содержит звуковой дорожки"},
        502: {"description": "Не удалось получить расшифровку GigaAM"},
        503: {"description": "Локальное распознавание недоступно"},
        504: {"description": "Локальное распознавание превысило лимит времени"},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}},
            },
        },
    },
)
@inject
async def transcribe_material(
    request: Request,
    review_id: ReviewId,
    material_id: MaterialId,
    reviews: FromDishka[BroadcastReviewRepository],
    transcriber: FromDishka[IVideoTranscriber],
    settings: FromDishka[Settings],
) -> Transcription:
    await _get_material(reviews, review_id, material_id)
    content_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if not (content_type == "application/octet-stream" or content_type.startswith("video/")):
        raise HTTPException(415, "Ожидается видеофайл.")

    with TemporaryDirectory(prefix="broadcast-video-") as directory:
        video = FilePath(directory) / "upload"
        size = 0
        with video.open("wb") as upload:
            async for chunk in request.stream():
                size += len(chunk)
                if size > settings.MATERIAL_VIDEO_MAX_BYTES:
                    megabytes = settings.MATERIAL_VIDEO_MAX_BYTES / (1024 * 1024)
                    raise HTTPException(413, f"Размер видео превышает лимит {megabytes:g} МБ.")
                await run_in_threadpool(upload.write, chunk)
        if not size:
            raise HTTPException(422, "Видео пустое.")
        try:
            return await transcriber.transcribe(video)
        except MediaDecodeError as exc:
            raise HTTPException(422, str(exc)) from exc


@router.post(
    "/{review_id}/{material_id}/comparison",
    summary="Сравнить расшифровку и описания кадров с эфирной запиской",
    response_model_exclude_none=True,
    responses={**MODEL_ERROR_RESPONSES, 404: {"description": "Проверка или сюжет не найдены"}},
)
@inject
async def compare_material(
    payload: ComparisonInput,
    review_id: ReviewId,
    material_id: MaterialId,
    reviews: FromDishka[BroadcastReviewRepository],
    agent: FromDishka[IMaterialComparisonAgent],
) -> MaterialComparison:
    material = await _get_material(reviews, review_id, material_id)
    return await agent.compare(material.description, payload.segments, payload.frames)


@router.post(
    "/{review_id}/{material_id}/frame-description",
    summary="Описать кадр с помощью Yandex AI Studio",
    responses={
        **MODEL_ERROR_RESPONSES,
        404: {"description": "Проверка или сюжет не найдены"},
        413: {"description": "Кадр больше 512 КиБ"},
        415: {"description": "Ожидается изображение image/jpeg"},
        422: {"description": "Не удалось прочитать JPEG"},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"image/jpeg": {"schema": {"type": "string", "format": "binary"}}},
        },
    },
)
@inject
async def describe_material_frame(
    request: Request,
    review_id: ReviewId,
    material_id: MaterialId,
    reviews: FromDishka[BroadcastReviewRepository],
    agent: FromDishka[IMediaDescriptionAgent],
) -> MediaDescription:
    await _get_material(reviews, review_id, material_id)
    content_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if content_type != "image/jpeg":
        raise HTTPException(415, "Ожидается кадр в формате JPEG.")

    jpeg = bytearray()
    async for chunk in request.stream():
        if len(jpeg) + len(chunk) > _FRAME_MAX_BYTES:
            raise HTTPException(413, "Размер кадра превышает 512 КиБ.")
        jpeg.extend(chunk)
    if not jpeg.startswith(b"\xff\xd8\xff") or not jpeg.endswith(b"\xff\xd9"):
        raise HTTPException(422, "Не удалось прочитать JPEG.")
    return MediaDescription(text=await agent.describe_frame(bytes(jpeg)))


@router.post(
    "/{review_id}/{material_id}/video-description",
    summary="Составить общее описание по кадрам и расшифровке",
    responses={**MODEL_ERROR_RESPONSES, 404: {"description": "Проверка или сюжет не найдены"}},
)
@inject
async def describe_material_video(
    payload: VideoDescriptionInput,
    review_id: ReviewId,
    material_id: MaterialId,
    reviews: FromDishka[BroadcastReviewRepository],
    agent: FromDishka[IMediaDescriptionAgent],
) -> MediaDescription:
    await _get_material(reviews, review_id, material_id)
    text = await agent.describe_video(payload.frames, payload.segments)
    return MediaDescription(text=text)
