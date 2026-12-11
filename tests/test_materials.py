import asyncio
import json
import unittest
from base64 import b64encode
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch
from xml.etree import ElementTree
from zipfile import ZipFile

import httpx
from fastapi.testclient import TestClient

from src.core.config import Settings
from src.domain.assessment import AssessmentResult, AssessmentRow, ReportMaterial
from src.domain.criteria import CriteriaList
from src.domain.exceptions import ModelUnavailable
from src.domain.materials import (
    FrameObservation,
    MaterialComparison,
    SpeechFragment,
    Transcription,
    TranscriptSegment,
)
from src.entrypoint.api import create_app
from src.infrastructure.broadcast_report import read_broadcast_materials
from src.infrastructure.sqlite import (
    SQLiteBroadcastReviewRepository,
    SQLiteDatabase,
    SQLiteMaterialCheckRepository,
    SQLiteRequirementsRepository,
)
from src.infrastructure.yandex.materials import YandexMaterialComparisonAgent

_SEGMENT = TranscriptSegment(
    start=1.2,
    end=4.8,
    text="В краевой больнице открыли новый корпус.",
    words=[SpeechFragment(start=1.2, end=1.3, text="В")],
)


async def store_review(database: SQLiteDatabase, source_text: str = "Эфирная записка") -> int:
    await database.initialize()
    project = await SQLiteRequirementsRepository(database).add(
        "Новости края", 2026, "Описание проекта", CriteriaList(criteria=[]), []
    )
    result = AssessmentResult(
        rows=[
            AssessmentRow(
                material=ReportMaterial(
                    id="M001",
                    number="12",
                    description="Информационный видеоматериал. Открытие корпуса краевой больницы.",
                    evidence="Исходная строка записки.",
                ),
                status="theme_unconfirmed",
                reason="Недостаточно данных.",
                references=[],
                checks=[],
            ),
            AssessmentRow(
                material=ReportMaterial(
                    id="M002",
                    number="13",
                    description="Ремонт дороги.",
                    evidence="Другая строка записки.",
                ),
                status="theme_unconfirmed",
                reason="Недостаточно данных.",
                references=[],
                checks=[],
            ),
        ],
        omitted_criteria_count=0,
    )
    if source_materials := read_broadcast_materials(source_text):
        result.rows = [result.rows[0].model_copy(update={"material": item}) for item in source_materials]
    record = await SQLiteBroadcastReviewRepository(database).add(project, "Апрель", source_text, result)
    return record.id


class MaterialWorkflowTests(unittest.TestCase):
    def test_reset_removes_only_the_selected_version_and_clears_its_export_cell(self) -> None:
        with TemporaryDirectory() as directory:
            settings = Settings(_env_file=None, SQLITE_PATH=Path(directory) / "database.sqlite3")
            database = SQLiteDatabase(settings.SQLITE_PATH)
            review_id = asyncio.run(store_review(database))
            checks = SQLiteMaterialCheckRepository(database)
            verdict = MaterialComparison(status="match", reason="Тестовый результат.", evidence=[])
            old = asyncio.run(checks.save(review_id, "M001", "старое.mp4", verdict))
            current = asyncio.run(checks.save(review_id, "M001", "новое.mp4", verdict))
            other = asyncio.run(checks.save(review_id, "M002", "второе.mp4", verdict))
            url = f"/v1/materials/{review_id}"
            path = f"{url}/M001/video-check"

            with TestClient(create_app(settings)) as client:
                stale = client.delete(path, params={"checked_at": old.checked_at.isoformat()})
                self.assertEqual(stale.status_code, 409)
                rows = client.get(url).json()["tables"][0]["rows"]
                self.assertEqual(rows[0]["check"], current.model_dump(mode="json"))

                params = {"checked_at": current.model_dump(mode="json")["checked_at"]}
                missing = client.delete(f"{url}/M999/video-check", params=params)
                self.assertEqual(missing.status_code, 404)
                self.assertEqual(client.delete(path, params=params).status_code, 204)
                self.assertEqual(client.delete(path, params=params).status_code, 204)

            with TestClient(create_app(settings)) as client:
                rows = client.get(url).json()["tables"][0]["rows"]
                self.assertIsNone(rows[0]["check"])
                self.assertEqual(rows[1]["check"], other.model_dump(mode="json"))
                exported = client.get(f"{url}/export.xlsx")
                with ZipFile(BytesIO(exported.content)) as archive:
                    sheet = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))
                ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
                self.assertEqual(sheet.findtext(".//s:c[@r='E2']/s:is/s:t", namespaces=ns), "")
                self.assertEqual(
                    sheet.findtext(".//s:c[@r='E3']/s:is/s:t", namespaces=ns),
                    "Соответствует описанию\nТестовый результат.",
                )

    def test_video_details_do_not_narrow_the_topic_in_the_broadcast_note(self) -> None:
        description = (
            "Расширенный видеоматериал по текущим событиям и темам. Капитальный ремонт школ"
        )
        speech = [
            SpeechFragment(
                start=0.24, end=18.5, text="Более 80% работ в школе № 94 уже закончено."
            ),
            SpeechFragment(
                start=82.52, end=103.34, text="Обновляется и филиал гимназии № 13."
            ),
        ]
        frames = [
            FrameObservation(time=36.703, text="В коридоре интервью с директором школы № 84."),
            FrameObservation(time=154.054, text="Паспорт капитального ремонта школы № 30."),
        ]
        speech_check = {
            "status": "match", "reason": "Речь о капитальном ремонте школ.", "evidence_ids": [1, 2],
        }
        invented_constraint = {
            "status": "mismatch",
            "reason": "Видео должно быть преимущественно о школе № 94.",
            "speech_check": speech_check,
            "visual_check": {
                "status": "mismatch",
                "reason": "Показаны школы № 84 и № 30 вместо школы № 94.",
                "evidence_ids": [1, 2],
                "contradicted_quote": "преимущественно в школе № 94",
            },
        }
        corrected = {
            "status": "match",
            "reason": "В кадре ремонт школ, в речи обсуждают ход работ в нескольких школах.",
            "speech_check": speech_check,
            "visual_check": {
                "status": "match", "reason": "Кадры показывают объекты капремонта.", "evidence_ids": [2],
            },
        }
        for reviewed, status in (
            (json.dumps(corrected), "match"),
            (json.dumps(invented_constraint), "insufficient"),
            (ModelUnavailable("Повторная сверка недоступна"), "insufficient"),
        ):
            with self.subTest(status=status, reviewed=type(reviewed).__name__):
                client = AsyncMock()
                client.respond.side_effect = [json.dumps(invented_constraint), reviewed]
                result = asyncio.run(YandexMaterialComparisonAgent(client).compare(
                    description, speech, frames,
                ))
                self.assertEqual(result.status, status)
                self.assertEqual(result.visual_check.status, status)
                self.assertEqual(result.speech_check.status, "match")
                self.assertEqual(client.respond.await_count, 2)
                first, repeat = [
                    call.args[0][0]["text"] for call in client.respond.await_args_list
                ]
                self.assertTrue(repeat.startswith("Повторно проверь"))
                for prompt in (first, repeat):
                    self.assertIn("Единственный эталон — поле description.", prompt)
                    self.assertIn("может быть шире видеосюжета", prompt)
                    self.assertIn("раскрывает её или один из её аспектов", prompt)
                    self.assertNotIn("школ", prompt.split("\n\n{", 1)[0].casefold())
                    reference = json.loads(prompt.rsplit("\n\n", 1)[1])["description"]
                    self.assertEqual(reference, description)

        explicit_description = "Капитальный ремонт только школы № 94"
        verified = {
            "status": "mismatch",
            "reason": "В программе только школа № 84.",
            "speech_check": {
                "status": "mismatch",
                "reason": "Диктор сообщает, что школа № 94 исключена из программы.",
                "evidence_ids": [1],
                "contradicted_quote": explicit_description,
            },
            "visual_check": corrected["visual_check"],
        }
        client = AsyncMock()
        client.respond.return_value = json.dumps(verified)
        other_speech = [
            SpeechFragment(start=0, end=3, text="Ремонтируют только школу № 84. Школа № 94 исключена."),
        ]
        result = asyncio.run(YandexMaterialComparisonAgent(client).compare(
            explicit_description, other_speech, frames,
        ))
        self.assertEqual(result.status, "mismatch")
        self.assertEqual(result.evidence, other_speech)
        self.assertEqual(client.respond.await_count, 2)

    def test_saves_video_check_per_row_and_exports_source_columns(self) -> None:
        source = (
            "№ п.п.\tТема сюжета\tДата выхода\tВремя выхода\tХронометраж\n"
            "1\tПервый сюжет\t03.04.2026 Повтор 04.04.2026\t19:00 07:00\t3.04\n"
            "1\tВторой сюжет\t06.04.2026\t=1+1\t2.47\n"
            "Итого 2 сюжета"
        )
        verdicts = iter(["match", "unavailable", "mismatch"])

        async def compare(_agent, description, _speech, _frames):
            self.assertEqual(description, "Первый сюжет")
            status = next(verdicts)
            if status == "unavailable":
                raise ModelUnavailable("Тестовая ошибка модели.")
            return MaterialComparison(status=status, reason="Обоснование.", evidence=[])

        async def suggest(_agent, _candidates, _speech, _frames):
            raise ModelUnavailable("Тестовая ошибка поиска другой строки.")

        with TemporaryDirectory() as directory:
            settings = Settings(_env_file=None, SQLITE_PATH=Path(directory) / "test.sqlite3")
            review_id = asyncio.run(store_review(SQLiteDatabase(settings.SQLITE_PATH), source))
            url = f"/v1/materials/{review_id}"
            payload = {
                "video_name": "сюжет.mp4",
                "segments": [],
                "frames": [{"time": 0.5, "text": "Кадр."}],
            }
            with (
                patch("src.infrastructure.yandex.materials.YandexMaterialComparisonAgent.compare", compare),
                patch(
                    "src.infrastructure.yandex.materials.YandexMaterialComparisonAgent.suggest_alternative",
                    suggest,
                ),
                TestClient(create_app(settings)) as client,
            ):
                detail = client.get(url).json()["tables"][0]
                self.assertEqual(detail["headers"], source.splitlines()[0].split("\t"))
                self.assertEqual(detail["rows"][0]["cells"], source.splitlines()[1].split("\t"))
                self.assertIsNone(detail["rows"][0]["check"])
                self.assertIsNone(detail["rows"][2]["material"])
                self.assertEqual(detail["rows"][2]["span"], 5)
                response = client.post(f"{url}/M999/video-check", json=payload)
                self.assertEqual(response.status_code, 404)
                checked = client.post(f"{url}/M001/video-check", json=payload)
                self.assertEqual(checked.status_code, 200, checked.text)
                self.assertEqual(checked.json()["comparison"]["status"], "match")
                failed = client.post(f"{url}/M001/video-check", json=payload)
                self.assertEqual(failed.status_code, 503)
                current = client.get(url).json()["tables"][0]["rows"][0]["check"]
                self.assertEqual(current, checked.json())
                updated = client.post(
                    f"{url}/M001/video-check", json={**payload, "video_name": "повтор.mp4"}
                )
                self.assertEqual(updated.json()["comparison"]["status"], "mismatch")

            with TestClient(create_app(settings)) as client:
                first, second, _summary = client.get(url).json()["tables"][0]["rows"]
                self.assertEqual(first["check"], updated.json())
                self.assertIsNone(second["check"])
                book = client.get(f"{url}/export.xlsx")
                self.assertEqual(book.status_code, 200)
                self.assertIn("spreadsheetml.sheet", book.headers["content-type"])
                self.assertIn(".xlsx", book.headers["content-disposition"])
                with ZipFile(BytesIO(book.content)) as archive:
                    self.assertIsNone(archive.testzip())
                    sheet = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))
                ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
                cells = {
                    cell.attrib["r"]: cell.findtext("s:is/s:t", namespaces=ns)
                    for cell in sheet.findall(".//s:c", ns)
                }
                self.assertEqual(cells["F1"], "Результат проверки видео")
                self.assertEqual(cells["C2"], "03.04.2026 Повтор 04.04.2026")
                self.assertEqual(cells["D2"], "19:00 07:00")
                self.assertEqual(cells["E2"], "3.04")
                self.assertEqual(cells["F2"], "Не соответствует описанию\nОбоснование.")
                self.assertEqual(cells["D3"], "=1+1")
                self.assertEqual(cells["F3"], "")
                self.assertEqual(sheet.findall(".//s:f", ns), [])
                self.assertEqual(sheet.find(".//s:mergeCell", ns).attrib["ref"], "A4:E4")

    def test_suggests_only_a_confirmed_alternative_in_the_same_note(self) -> None:
        note = (
            "№\tТема сюжета\n"
            "1\tВ школе открыли спортзал\n"
            "2\tОткрытие нового корпуса больницы\n"
            "3\tРемонт автомобильной дороги"
        )
        mismatch = {
            "status": "mismatch",
            "reason": "Видно здание больницы и слышно рассказ об открытии корпуса.",
            "visual_check": {"status": "mismatch", "reason": "Показана больница.", "evidence_ids": [1]},
            "speech_check": {"status": "mismatch", "reason": "Речь о больнице.", "evidence_ids": [1]},
        }
        confirmation = {
            **mismatch,
            "status": "match",
            "visual_check": {**mismatch["visual_check"], "status": "match"},
            "speech_check": {**mismatch["speech_check"], "status": "match"},
        }
        outputs = iter([
            mismatch, {"material_id": "M002"}, confirmation,
            mismatch, {"material_id": None},
            mismatch, {"material_id": "M999"},
            mismatch, {"material_id": "M003"}, mismatch,
            confirmation,
        ])
        calls: list[dict] = []
        latest: dict = {}

        def respond(request: httpx.Request) -> httpx.Response:
            nonlocal latest
            data = json.loads(request.content)
            prompt = data["input"][0]["content"][0]["text"]
            if not prompt.startswith("Повторно проверь"):
                received = json.loads(prompt.rsplit("\n\n", 1)[1])
                calls.append(received)
                latest = next(outputs)
                if latest.get("status") == "mismatch":
                    latest = {
                        **latest,
                        "visual_check": {
                            **latest["visual_check"], "contradicted_quote": received["description"],
                        },
                        "speech_check": {
                            **latest["speech_check"], "contradicted_quote": received["description"],
                        },
                    }
            return httpx.Response(
                200, json={"status": "completed", "output_text": json.dumps(latest)}
            )

        with TemporaryDirectory() as directory:
            settings = Settings(
                _env_file=None,
                SQLITE_PATH=Path(directory) / "database.sqlite3",
                YANDEX_API_KEY="test-key",
                YANDEX_FOLDER_ID="test-folder",
            )
            database = SQLiteDatabase(settings.SQLITE_PATH)
            review_id = asyncio.run(store_review(database, note))
            asyncio.run(store_review(database, "№\tТема сюжета\n1\tСюжет из другой записки"))
            url = f"/v1/materials/{review_id}"
            payload = {
                "video_name": "материал.mp4",
                "segments": [_SEGMENT.model_dump(exclude={"words"})],
                "frames": [{"time": 0.5, "text": "Посетители входят в корпус больницы."}],
            }
            original_client = httpx.AsyncClient
            with (
                patch(
                    "src.infrastructure.yandex.provider.httpx.AsyncClient",
                    side_effect=lambda **kwargs: original_client(
                        **kwargs, transport=httpx.MockTransport(respond)
                    ),
                ),
                TestClient(create_app(settings)) as client,
            ):
                result = client.post(f"{url}/M001/video-check", json=payload)
                self.assertEqual(result.status_code, 200, result.text)
                comparison = result.json()["comparison"]
                self.assertEqual(comparison["status"], "mismatch")
                self.assertEqual(comparison["suggestion"], {
                    "material_id": "M002", "number": "2", "reason": confirmation["reason"],
                })
                self.assertEqual([item["id"] for item in calls[1]["candidates"]], ["M002", "M003"])
                self.assertEqual(calls[2]["description"], "Открытие нового корпуса больницы")

                rows = client.get(url).json()["tables"][0]["rows"]
                self.assertEqual(rows[0]["check"]["comparison"], comparison)
                self.assertIsNone(rows[1]["check"])
                exported = client.get(f"{url}/export.xlsx")
                with ZipFile(BytesIO(exported.content)) as archive:
                    sheet = archive.read("xl/worksheets/sheet1.xml").decode()
                self.assertIn("Возможно, видео относится к сюжету № 2.", sheet)

                for case in ("ambiguous", "invalid id", "failed verification"):
                    with self.subTest(case=case):
                        response = client.post(f"{url}/M001/video-check", json=payload)
                        self.assertEqual(response.status_code, 200, response.text)
                        self.assertIsNone(response.json()["comparison"]["suggestion"])
                self.assertEqual(len(calls), 10)
                matched = client.post(f"{url}/M002/video-check", json=payload)
                self.assertEqual(matched.json()["comparison"]["status"], "match")
                self.assertIsNone(matched.json()["comparison"]["suggestion"])
                self.assertEqual(len(calls), 11)

    def test_comparison_combines_speech_and_frames_and_checks_evidence(self) -> None:
        speech = _SEGMENT.model_dump(exclude={"words"})
        related_frame = {"time": 3.2, "text": "Посетители входят в новый корпус больницы."}
        conflicting_frame = {"time": 4.1, "text": "В кадре ремонт дороги и укладка асфальта."}
        outcomes = iter(
            [
                ("match", "match", [1], "match", [1]),
                ("match", "match", [1], "mismatch", [1]),
                ("match", "match", [1], "match", []),
                ("match", "match", [1], "match", [99]),
                ("match", "insufficient", [], "match", [1]),
                ("match", "match", [], "match", [1]),
                ("mismatch", "match", [1], "mismatch", [99]),
            ]
        )
        inputs: list[dict] = []
        latest: dict = {}

        def respond(request: httpx.Request) -> httpx.Response:
            nonlocal latest
            data = json.loads(request.content)
            self.assertEqual(request.url.path, "/v1/responses")
            prompt = data["input"][0]["content"][0]["text"]
            if prompt.startswith("Повторно проверь"):
                return httpx.Response(
                    200, json={"status": "completed", "output_text": json.dumps(latest)}
                )
            inputs.append(json.loads(prompt.rsplit("\n\n", 1)[1]))
            status, speech_status, speech_ids, visual_status, frame_ids = next(outcomes)
            frames = inputs[-1]["frames"]
            latest = {
                "status": status,
                "reason": "Вывод по видео.",
                "speech_check": {
                    "status": speech_status,
                    "reason": "В репортаже говорят об открытии корпуса.",
                    "evidence_ids": speech_ids,
                },
                "visual_check": {
                    "status": visual_status,
                    "reason": frames[0]["text"] if frames else "Мало кадров.",
                    "evidence_ids": frame_ids,
                    "contradicted_quote": (
                        "Открытие корпуса краевой больницы" if visual_status == "mismatch" else None
                    ),
                },
            }
            return httpx.Response(
                200, json={"status": "completed", "output_text": json.dumps(latest)}
            )

        with TemporaryDirectory() as directory:
            settings = Settings(
                _env_file=None,
                SQLITE_PATH=Path(directory) / "test.sqlite3",
                YANDEX_API_KEY="test-key",
                YANDEX_FOLDER_ID="test-folder",
            )
            review_id = asyncio.run(store_review(SQLiteDatabase(settings.SQLITE_PATH)))
            path = f"/v1/materials/{review_id}/M001/comparison"
            original_client = httpx.AsyncClient
            with (
                patch(
                    "src.infrastructure.yandex.provider.httpx.AsyncClient",
                    side_effect=lambda **kwargs: original_client(
                        **kwargs, transport=httpx.MockTransport(respond)
                    ),
                ),
                TestClient(create_app(settings)) as client,
            ):
                with_sources = {"segments": [speech], "frames": [related_frame]}
                cases = [
                    (
                        "both agree",
                        with_sources,
                        ("match", "match", "match"),
                        [speech],
                        [related_frame],
                    ),
                    (
                        "visual contradiction overrides speech and overall match",
                        {"segments": [speech], "frames": [conflicting_frame]},
                        ("mismatch", "match", "mismatch"),
                        [speech],
                        [conflicting_frame],
                    ),
                    (
                        "missing video",
                        {"segments": [speech], "frames": []},
                        ("insufficient", "match", "insufficient"),
                        [speech],
                        [],
                    ),
                    (
                        "unknown frame reference",
                        with_sources,
                        ("insufficient", "match", "insufficient"),
                        [speech],
                        [],
                    ),
                    (
                        "visual evidence alone",
                        {"segments": [], "frames": [related_frame]},
                        ("match", "insufficient", "match"),
                        [],
                        [related_frame],
                    ),
                    (
                        "omitted speech evidence",
                        with_sources,
                        ("insufficient", "insufficient", "match"),
                        [],
                        [related_frame],
                    ),
                    (
                        "unverifiable contradiction",
                        with_sources,
                        ("insufficient", "match", "insufficient"),
                        [speech],
                        [],
                    ),
                ]
                for name, payload, statuses, expected_speech, expected_frames in cases:
                    with self.subTest(case=name):
                        response = client.post(path, json=payload)
                        self.assertEqual(response.status_code, 200, response.text)
                        result = response.json()
                        self.assertEqual(result["status"], statuses[0])
                        self.assertEqual(result["speech_check"]["status"], statuses[1])
                        self.assertEqual(result["visual_check"]["status"], statuses[2])
                        self.assertEqual(result["evidence"], expected_speech)
                        self.assertEqual(result["visual_evidence"], expected_frames)
                        if result["status"] == "mismatch":
                            self.assertEqual(result["reason"], conflicting_frame["text"])
                empty = client.post(path, json={"segments": [], "frames": []})
                self.assertEqual(empty.status_code, 422)

        self.assertEqual(inputs[0], {
            "description": "Информационный видеоматериал. Открытие корпуса краевой больницы.",
            "speech": [{"id": 1, **speech}],
            "frames": [{"id": 1, **related_frame}],
        })
        self.assertEqual(len(inputs), 7)

    def test_video_description_uses_observations_and_optional_transcript(self) -> None:
        jpeg = b"\xff\xd8\xffframe\xff\xd9"
        caption = "Видно здание с вывеской «Больница»."
        overview = "Сюжет посвящён открытию больничного корпуса."
        calls: list[dict] = []
        upstream_responses = iter([
            (200, {"status": "completed", "output": [
                {"type": "reasoning"},
                {"type": "message", "content": [{"type": "output_text", "text": caption}]},
            ]}),
            (200, {"status": "completed", "output_text": overview}),
            (200, {"status": "completed", "output_text": caption}),
            (429, {}),
            (200, {"status": "incomplete", "output_text": "Часть описания."}),
        ])

        def respond(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.path, "/v1/responses")
            self.assertEqual(request.headers["Authorization"], "Api-Key test-key")
            self.assertEqual(request.headers["OpenAI-Project"], "test-folder")
            data = json.loads(request.content)
            self.assertEqual(data["model"], "gpt://test-folder/qwen3.6-35b-a3b")
            self.assertFalse(data["store"])
            calls.append(data)
            status, response = next(upstream_responses)
            return httpx.Response(status, json=response)

        with TemporaryDirectory() as directory:
            settings = Settings(
                _env_file=None,
                SQLITE_PATH=Path(directory) / "test.sqlite3",
                YANDEX_API_KEY="test-key",
                YANDEX_FOLDER_ID="test-folder",
            )
            review_id = asyncio.run(store_review(SQLiteDatabase(settings.SQLITE_PATH)))
            path = f"/v1/materials/{review_id}/M001"
            original_client = httpx.AsyncClient
            with (
                patch(
                    "src.infrastructure.yandex.provider.httpx.AsyncClient",
                    side_effect=lambda **kwargs: original_client(
                        **kwargs, transport=httpx.MockTransport(respond)
                    ),
                ),
                TestClient(create_app(settings)) as client,
            ):
                summary_url = f"{path}/video-description"
                frame_url = f"{path}/frame-description"
                headers = {"Content-Type": "image/jpeg"}
                self.assertEqual(client.post(frame_url, content=jpeg).status_code, 415)
                self.assertEqual(client.post(frame_url, headers=headers).status_code, 422)
                oversized = b"x" * (512 * 1024 + 1)
                self.assertEqual(
                    client.post(frame_url, content=oversized, headers=headers).status_code, 413
                )
                self.assertEqual(client.post(summary_url, json={"frames": []}).status_code, 422)
                self.assertEqual(calls, [])

                frame = client.post(frame_url, content=jpeg, headers=headers)
                self.assertEqual(frame.status_code, 200)
                self.assertEqual(frame.json(), {"text": caption})
                inputs = calls[0]["input"][0]["content"]
                self.assertEqual(inputs[1]["type"], "input_image")
                self.assertEqual(
                    inputs[1]["image_url"], f"data:image/jpeg;base64,{b64encode(jpeg).decode()}"
                )

                frames = [{"time": 8, "text": "В конце показан фасад."}, {"time": 2, "text": caption}]
                speech = _SEGMENT.model_dump(exclude={"words"})
                summary = client.post(summary_url, json={"frames": frames, "segments": [speech]})
                self.assertEqual(summary.status_code, 200)
                self.assertEqual(summary.json(), {"text": overview})
                prompt = calls[1]["input"][0]["content"][0]["text"]
                self.assertEqual(json.loads(prompt.split("\n\n", 1)[1]), {
                    "frames": frames[::-1],
                    "speech": [speech],
                })
                silent = client.post(summary_url, json={"frames": frames})
                self.assertEqual(silent.json(), {"text": caption})

                unavailable = client.post(frame_url, content=jpeg, headers=headers)
                self.assertEqual(unavailable.status_code, 503)
                incomplete = client.post(summary_url, json={"frames": frames})
                self.assertEqual(incomplete.status_code, 502)
                self.assertNotIn("Часть описания", incomplete.text)
                self.assertEqual(len(calls), 5)

    def test_transcribes_and_compares_a_selected_material_without_saving_results(self) -> None:
        uploaded: list[Path] = []
        requests: list[dict[str, object]] = []

        async def transcribe(_service: object, path: Path) -> Transcription:
            self.assertEqual(path.read_bytes(), b"fake video")
            uploaded.append(path)
            return Transcription(segments=[_SEGMENT])

        async def complete(_client: object, _system: str, prompt: str) -> str:
            requests.append(json.loads(prompt))
            matching = len(requests) == 1
            return json.dumps(
                {
                    "status": "match" if matching else "mismatch",
                    "reason": (
                        "Речь подтверждает открытие корпуса."
                        if matching
                        else "Речь о больнице, а в описании указан ремонт дороги."
                    ),
                    "evidence_ids": [1] if len(requests) <= 2 else [99],
                }
            )

        with TemporaryDirectory() as directory:
            settings = Settings(
                _env_file=None,
                SQLITE_PATH=Path(directory) / "test.sqlite3",
                MATERIAL_VIDEO_MAX_BYTES=10,
            )
            review_id = asyncio.run(store_review(SQLiteDatabase(settings.SQLITE_PATH)))
            base = f"/v1/materials/{review_id}"
            with (
                patch(
                    "src.infrastructure.video_transcription.GigaAMTranscriber.transcribe",
                    transcribe,
                ),
                patch("src.infrastructure.yandex.client.YandexChatModel.complete_json", complete),
                TestClient(create_app(settings)) as client,
            ):
                saved = client.get(f"/v1/broadcast-reviews/{review_id}").json()
                headers = {"content-type": "video/mp4"}
                invalid = client.post(
                    f"{base}/M999/transcription", content=b"fake video", headers=headers
                )
                self.assertEqual(invalid.status_code, 404)
                oversized = client.post(
                    f"{base}/M001/transcription", content=b"fake video!", headers=headers
                )
                self.assertEqual(oversized.status_code, 413)
                response = client.post(
                    f"{base}/M001/transcription", content=b"fake video", headers=headers
                )
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json(), {"segments": [_SEGMENT.model_dump()]})
                self.assertEqual(len(uploaded), 1)
                self.assertFalse(uploaded[0].exists())

                payload = {"segments": [_SEGMENT.model_dump(exclude={"words"})]}
                response = client.post(f"{base}/M001/comparison", json=payload)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["status"], "match")
                self.assertEqual(response.json()["evidence"], payload["segments"])
                self.assertNotIn("visual_evidence", response.json())
                self.assertNotIn("visual_check", response.json())
                self.assertNotIn("speech_check", response.json())
                self.assertEqual(requests[0]["description"], "Открытие корпуса краевой больницы.")
                self.assertEqual(requests[0]["speech"], [{"id": 1, "text": _SEGMENT.text}])

                response = client.post(f"{base}/M002/comparison", json=payload)
                self.assertEqual(response.json()["status"], "mismatch")
                self.assertEqual(response.json()["evidence"], payload["segments"])
                self.assertEqual(requests[1]["description"], "Ремонт дороги.")

                response = client.post(f"{base}/M002/comparison", json=payload)
                self.assertEqual(response.json()["status"], "insufficient")
                self.assertEqual(response.json()["evidence"], [])
                self.assertEqual(client.get(f"/v1/broadcast-reviews/{review_id}").json(), saved)
