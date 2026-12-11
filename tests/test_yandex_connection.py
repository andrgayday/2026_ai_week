import json
import ssl
import unittest

import httpx

from src.core.config import Settings
from src.domain.exceptions import ModelUpstreamError
from src.infrastructure.yandex.client import YandexChatModel


class YandexConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_json_mode_does_not_send_schema(self) -> None:
        def respond(request: httpx.Request) -> httpx.Response:
            data = json.loads(request.content)
            self.assertEqual(data["response_format"], {"type": "json_object"})
            self.assertEqual(data["messages"][0]["content"], "Ответь в JSON.")
            return httpx.Response(
                200, json={"choices": [{"message": {"content": '{"results":[]}'}}]}
            )

        async with httpx.AsyncClient(
            base_url="https://ai.api.cloud.yandex.net/v1", transport=httpx.MockTransport(respond)
        ) as client:
            settings = Settings(
                _env_file=None, YANDEX_API_KEY="test-key", YANDEX_FOLDER_ID="test-folder"
            )
            reply = await YandexChatModel(client, settings).complete_json(
                "Ответь в JSON.", "Текст."
            )

        self.assertEqual(reply, '{"results":[]}')

    async def test_bad_request_classifies_rejection_without_logging_document(self) -> None:
        def respond(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                400,
                headers={"x-request-id": "test-request-123"},
                json={
                    "error": {
                        "param": "response_format",
                        "message": "Unsupported JSON schema in request containing private text.",
                    }
                },
            )

        async with httpx.AsyncClient(
            base_url="https://ai.api.cloud.yandex.net/v1", transport=httpx.MockTransport(respond)
        ) as client:
            settings = Settings(
                _env_file=None, YANDEX_API_KEY="test-key", YANDEX_FOLDER_ID="test-folder"
            )
            with self.assertLogs("src.infrastructure.yandex.client", level="WARNING") as logs:
                with self.assertRaisesRegex(ModelUpstreamError, "не принят формат ответа модели"):
                    await YandexChatModel(client, settings).complete_json(
                        "Ответь в JSON.", "private text"
                    )

        self.assertIn("request_id=test-request-123", logs.output[0])
        self.assertNotIn("private text", logs.output[0])

    async def test_retries_tls_eof_during_connection(self) -> None:
        requests: list[httpx.Request] = []

        def respond(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if len(requests) == 1:
                raise httpx.ConnectError("TLS EOF", request=request) from ssl.SSLEOFError(
                    ssl.SSL_ERROR_EOF, "unexpected EOF"
                )
            return httpx.Response(
                200, json={"choices": [{"message": {"content": '{"ready":true}'}}]}
            )

        async with httpx.AsyncClient(
            base_url="https://ai.api.cloud.yandex.net/v1", transport=httpx.MockTransport(respond)
        ) as client:
            settings = Settings(
                _env_file=None, YANDEX_API_KEY="test-key", YANDEX_FOLDER_ID="test-folder"
            )
            reply = await YandexChatModel(client, settings).complete_json("Ответь в JSON.", "Текст.")

        self.assertEqual(reply, '{"ready":true}')
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0].content, requests[1].content)

    async def test_does_not_repeat_a_read_error(self) -> None:
        request_count = 0

        def respond(request: httpx.Request) -> httpx.Response:
            nonlocal request_count
            request_count += 1
            raise httpx.ReadError("connection lost after sending", request=request)

        async with httpx.AsyncClient(
            base_url="https://ai.api.cloud.yandex.net/v1", transport=httpx.MockTransport(respond)
        ) as client:
            settings = Settings(
                _env_file=None, YANDEX_API_KEY="test-key", YANDEX_FOLDER_ID="test-folder"
            )
            with self.assertRaises(ModelUpstreamError):
                await YandexChatModel(client, settings).complete_json("Ответь в JSON.", "Текст.")

        self.assertEqual(request_count, 1)
