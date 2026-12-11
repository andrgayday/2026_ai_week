import asyncio
import logging
import re
import socket
import ssl

import httpx

from src.core.config import Settings
from src.domain.exceptions import ModelTimeout, ModelUnavailable, ModelUpstreamError

logger = logging.getLogger(__name__)


def _connection_cause(error: httpx.ConnectError) -> BaseException:
    cause: BaseException = error
    seen = {id(cause)}
    while next_cause := cause.__cause__ or cause.__context__:
        if id(next_cause) in seen:
            break
        seen.add(id(next_cause))
        cause = next_cause
    return cause


def _bad_request_reason(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        body = {}
    error = body.get("error", body) if isinstance(body, dict) else {}
    param = ""
    if isinstance(error, dict):
        param = error.get("param") or ""
        error = " ".join(str(error.get(field) or "") for field in ("param", "message", "code"))
    error_text = error.lower() if isinstance(error, str) else ""
    if any(
        field in error_text for field in ("response_format", "json_schema", "json_object", "schema")
    ):
        return "не принят формат ответа модели"
    if any(word in error_text for word in ("context length", "context window", "too many tokens")):
        return "превышен размер контекста модели"
    if any(
        field in error_text for field in ("max_tokens", "max_completion_tokens", "max_output_tokens")
    ):
        return "отклонён лимит токенов ответа"
    if param == "model" or "unsupported model" in error_text:
        return "отклонён идентификатор модели"
    return "отклонены параметры запроса"


class YandexChatModel:
    def __init__(self, client: httpx.AsyncClient, settings: Settings) -> None:
        self._client = client
        self._settings = settings

    async def complete_structured(
        self, name: str, system_prompt: str, text: str, schema: dict[str, object]
    ) -> str:
        return await self._complete_document(
            system_prompt,
            text,
            {
                "type": "json_schema",
                "json_schema": {"name": name, "schema": schema},
            },
        )

    async def complete_json(self, system_prompt: str, text: str) -> str:
        return await self._complete_document(system_prompt, text, {"type": "json_object"})

    async def _complete_document(
        self, system_prompt: str, text: str, response_format: dict[str, object]
    ) -> str:
        return await self._complete(
            {
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": text},
                ],
                "max_tokens": self._settings.YANDEX_CRITERIA_MAX_TOKENS,
                "temperature": 0,
                "response_format": response_format,
            },
            timeout=self._settings.YANDEX_CRITERIA_TIMEOUT_SECONDS,
        )

    async def respond(self, content: list[dict[str, str]], *, max_output_tokens: int) -> str:
        response = await self._request(
            "responses",
            {
                "input": [{"role": "user", "content": content}],
                "max_output_tokens": max_output_tokens,
                "reasoning": {"effort": "none"},
                "store": False,
            },
            model=self._settings.YANDEX_VISION_MODEL,
            timeout=self._settings.YANDEX_CRITERIA_TIMEOUT_SECONDS,
        )
        try:
            data = response.json()
            status = data["status"]
            if status != "completed":
                raise ModelUpstreamError("Модель не завершила описание.")
            content_text = data.get("output_text")
            if not isinstance(content_text, str) or not content_text.strip():
                content_text = "\n".join(
                    part["text"]
                    for item in data["output"]
                    if item["type"] == "message"
                    for part in item["content"]
                    if part["type"] == "output_text"
                )
        except (ValueError, KeyError, TypeError) as exc:
            raise ModelUpstreamError(
                "Yandex AI Studio вернула описание в неожиданном формате."
            ) from exc
        if not content_text.strip():
            raise ModelUpstreamError("Модель вернула пустое описание.")
        return content_text.strip()

    async def _send(
        self, path: str, payload: dict[str, object], headers: dict[str, str], timeout: float
    ) -> httpx.Response:
        request = self._client.build_request(
            "POST", path, headers=headers, json=payload, timeout=timeout
        )
        try:
            return await self._client.send(request)
        except httpx.ConnectError as exc:
            if not isinstance(_connection_cause(exc), ssl.SSLEOFError):
                raise
            logger.info(
                "Установка TLS-соединения прервалась. Повторяем подключение к Yandex AI Studio."
            )
            await asyncio.sleep(0.25)
        return await self._client.send(request)

    async def _request(
        self, path: str, request: dict[str, object], *, model: str, timeout: float
    ) -> httpx.Response:
        api_key = self._settings.YANDEX_API_KEY.get_secret_value().strip()
        folder_id = self._settings.YANDEX_FOLDER_ID
        if not api_key or not folder_id:
            raise ModelUnavailable("Заполните YANDEX_API_KEY и YANDEX_FOLDER_ID в файле .env.")

        payload = {
            "model": f"gpt://{folder_id}/{model}",
            "stream": False,
            **request,
        }
        try:
            response = await self._send(
                path,
                payload,
                headers={"Authorization": f"Api-Key {api_key}", "OpenAI-Project": folder_id},
                timeout=timeout,
            )
            response.raise_for_status()
            return response
        except httpx.TimeoutException as exc:
            raise ModelTimeout("Yandex AI Studio не ответила вовремя. Повторите запрос.") from exc
        except httpx.ConnectError as exc:
            cause = _connection_cause(exc)
            logger.warning(
                "Не удалось подключиться к Yandex AI Studio (%s, %s, errno=%s)",
                self._settings.YANDEX_BASE_URL.host,
                type(cause).__name__,
                getattr(cause, "errno", None),
            )
            if isinstance(cause, socket.gaierror):
                raise ModelUpstreamError(
                    "DNS не смог определить адрес Yandex AI Studio. "
                    "Проверьте соединение из терминала, где запущено приложение."
                ) from exc
            if isinstance(cause, ssl.SSLCertVerificationError):
                raise ModelUpstreamError(
                    "Не удалось проверить TLS-сертификат Yandex AI Studio. "
                    "Проверьте доверенные сертификаты в среде запуска приложения."
                ) from exc
            if isinstance(cause, ssl.SSLEOFError):
                raise ModelUpstreamError(
                    "Соединение с Yandex AI Studio оборвалось при установке TLS. "
                    "Повторное подключение тоже не удалось."
                ) from exc
            raise ModelUpstreamError("Не удалось подключиться к Yandex AI Studio.") from exc
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            if code == 400:
                reason = _bad_request_reason(exc.response)
                request_id = exc.response.headers.get("x-request-id", "")
                safe_id = request_id if re.fullmatch(r"[a-zA-Z0-9._-]{1,128}", request_id) else "-"
                logger.warning(
                    "Yandex AI Studio вернула HTTP 400 (%s, request_id=%s)", reason, safe_id
                )
                raise ModelUpstreamError(f"Yandex AI Studio вернула HTTP 400: {reason}.") from exc
            logger.warning("Yandex AI Studio вернула HTTP %d", code)
            if code in (401, 403):
                raise ModelUpstreamError(
                    "Yandex AI Studio отклонила запрос. Проверьте ключ и доступ к каталогу."
                ) from exc
            if code == 429:
                raise ModelUnavailable(
                    "Достигнут лимит запросов Yandex AI Studio. Попробуйте позже."
                ) from exc
            raise ModelUpstreamError("Yandex AI Studio вернула ошибку.") from exc
        except httpx.RequestError as exc:
            logger.warning("Ошибка соединения с Yandex AI Studio (%s)", type(exc).__name__)
            raise ModelUpstreamError("Не удалось связаться с Yandex AI Studio.") from exc

    async def _complete(
        self, request: dict[str, object], *, timeout: float
    ) -> str:
        response = await self._request(
            "chat/completions", request, model=self._settings.YANDEX_MODEL, timeout=timeout
        )
        try:
            choice = response.json()["choices"][0]
            content = choice["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ModelUpstreamError(
                "Yandex AI Studio вернула ответ неожиданного формата."
            ) from exc
        finish_reason = choice.get("finish_reason")
        if finish_reason == "length":
            raise ModelUpstreamError(
                "Результат не уместился в ответ модели. Сократите входные данные и повторите."
            )
        if finish_reason not in (None, "stop"):
            raise ModelUpstreamError("Модель не завершила обработку документа.")
        if not isinstance(content, str) or not content.strip():
            raise ModelUpstreamError("Модель вернула пустой ответ.")
        return content.strip()
