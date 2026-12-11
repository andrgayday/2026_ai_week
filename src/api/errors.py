from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from src.api.v1.schemas import ErrorResponse
from src.domain.exceptions import ModelTimeout, ModelUnavailable, ModelUpstreamError

MODEL_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    502: {"model": ErrorResponse, "description": "Ошибка Yandex AI Studio"},
    503: {"model": ErrorResponse, "description": "Модель недоступна"},
    504: {"model": ErrorResponse, "description": "Время ожидания ответа модели истекло"},
}

_STATUS_BY_EXCEPTION = {ModelUpstreamError: 502, ModelUnavailable: 503, ModelTimeout: 504}


async def model_error_response(_request: Request, exc: Exception) -> JSONResponse:
    status_code = next(
        (
            status
            for error_type, status in _STATUS_BY_EXCEPTION.items()
            if isinstance(exc, error_type)
        ),
        502,
    )
    return JSONResponse(status_code=status_code, content={"detail": str(exc)})


def register_model_error_handlers(app: FastAPI) -> None:
    for error_type in _STATUS_BY_EXCEPTION:
        app.add_exception_handler(error_type, model_error_response)
