import json
import re
import unittest
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from pydantic import SecretStr

from src.core.config import Settings
from src.entrypoint.api import create_app
from src.infrastructure.broadcast_report import read_broadcast_materials
from src.infrastructure.monthly_plan import read_monthly_plan

MATERIALS = Path(__file__).resolve().parents[1] / "materials"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class MonthlyPlanTests(unittest.TestCase):
    def test_reads_rows_from_word_copy_with_one_cell_per_line(self) -> None:
        contents = (
            "Месяц 2026 года\nРасширенные видеоматериалы\nИнформационные видеоматериалы\n"
            "Рубрики программы\nОбщее количество материалов\n"
            "июль\n6\n5\n0\n11\nавгуст\n7\n4\n1\n12"
        )

        self.assertEqual(
            [row.model_dump() for row in read_monthly_plan(contents, 2026)],
            [
                {"month": 7, "expanded": 6, "news": 5, "rubrics": 0, "total": 11},
                {"month": 8, "expanded": 7, "news": 4, "rubrics": 1, "total": 12},
            ],
        )

    def test_rejects_an_incomplete_month_instead_of_saving_a_partial_plan(self) -> None:
        contents = (
            "Месяц 2026 года Расширенные видеоматериалы Информационные видеоматериалы "
            "Рубрики программы Общее количество материалов\n"
            "июль 6 5 0 11\nавгуст 7 4"
        )

        with self.assertRaisesRegex(ValueError, "август"):
            read_monthly_plan(contents, 2026)


class SavedReviewTests(unittest.TestCase):
    @unittest.skipUnless(which("pdftotext"), "Poppler is needed to read the PDF fixture")
    def test_imports_pdf_columns_and_joins_split_rows_without_moving_dates(self) -> None:
        with TemporaryDirectory() as directory:
            settings = Settings(_env_file=None, SQLITE_PATH=Path(directory) / "database.sqlite3")
            with TestClient(create_app(settings)) as client:
                document = client.post(
                    "/v1/assessment/document",
                    headers={"Content-Type": "application/pdf"},
                    content=(MATERIALS / "scan.pdf").read_bytes(),
                )
                self.assertEqual(document.status_code, 200, document.text)
                data = document.json()
        text = data["text"]
        rows = read_broadcast_materials(text)
        self.assertEqual([row.number for row in rows], [str(i) for i in range(1, 14)])
        self.assertEqual(text.splitlines()[0].split("\t")[-2:], ["Время выхода", "Хронометраж"])
        self.assertEqual([rows[i].duration for i in (3, 5, 6, 7)], ["1:10", "2:29", "3:23", "11:21"])
        self.assertEqual(rows[6].broadcast_date, "17.04.2026")
        self.assertIn("19:00 07:00 12:00", rows[6].evidence)
        self.assertEqual(rows[0].broadcast_date, "")
        self.assertTrue(any("Проверьте даты" in warning for warning in data["warnings"]))

    def test_persists_project_plan_and_linked_broadcast_review_across_restarts(self) -> None:
        calls: list[str] = []

        def respond(request: httpx.Request) -> httpx.Response:
            data = json.loads(request.content)
            mode = data["response_format"]["type"]
            calls.append(mode)
            text = data["messages"][-1]["content"]
            if mode == "json_schema":
                numbered = re.findall(r"^\[(\d+)\] (.+)$", text, re.MULTILINE)

                def reference(phrase: str) -> dict[str, int]:
                    index = next(int(i) for i, line in numbered if phrase in line)
                    return {"source_start": index, "source_end": index}

                answer = {
                    "criteria": [
                        {
                            "requirement": "Хронометраж расширенного видеоматериала не менее 2:20.",
                            "target": "material",
                            **reference("Хронометраж расширенного видеоматериала составляет"),
                        },
                        {
                            "requirement": "Хронометраж информационного видеоматериала не менее 1:10.",
                            "target": "material",
                            **reference("Хронометраж информационного видеоматериала составляет"),
                        },
                        {
                            "requirement": "Хронометраж рубрики не менее 11 минут.",
                            "target": "material",
                            **reference("Хронометраж рубрики программы составляет"),
                        },
                    ],
                    "goals": [
                        {
                            "text": "Рассказывать о социально-экономическом развитии края.",
                            **reference("социально-экономическое развитие"),
                        }
                    ],
                    "tasks": [],
                }
            else:
                body = json.loads(text)
                self.assertEqual(set(body), {"goals", "tasks", "materials"})
                answer = {
                    "results": [
                        {
                            "material_id": item["material_id"],
                            "kind": "theme",
                            "status": "match",
                            "reason": "Тестовый тематический вывод.",
                            "reference_ids": "G001",
                            "evidence": item["subject"],
                        }
                        for item in body["materials"]
                    ]
                }
            return httpx.Response(
                200, json={"choices": [{"message": {"content": json.dumps(answer)}}]}
            )

        async_client = httpx.AsyncClient

        def model_client(*, base_url: str, timeout: float) -> httpx.AsyncClient:
            return async_client(
                base_url=base_url, timeout=timeout, transport=httpx.MockTransport(respond)
            )

        text = (MATERIALS / "Описание проекта.md").read_text(encoding="utf-8")
        with TemporaryDirectory() as directory:
            settings = Settings(
                _env_file=None,
                SQLITE_PATH=Path(directory) / "data" / "test.sqlite3",
                YANDEX_FOLDER_ID="test-folder",
                YANDEX_API_KEY=SecretStr("local-test"),
            )
            with patch("src.infrastructure.yandex.provider.httpx.AsyncClient", new=model_client):
                with TestClient(create_app(settings)) as client:
                    self.assertEqual(client.get("/v1/requirements").json(), [])
                    self.assertEqual(client.get("/v1/broadcast-reviews").json(), [])
                    wrong_year = client.post(
                        "/v1/requirements", json={"name": "Проект", "year": 2025, "text": text}
                    )
                    self.assertEqual(wrong_year.status_code, 422)
                    self.assertEqual(calls, [])
                    response = client.post(
                        "/v1/requirements",
                        json={"name": "Новости края", "year": 2026, "text": text},
                    )
                    self.assertEqual(response.status_code, 201, response.text)
                    requirements = response.json()
                    self.assertEqual(len(requirements["monthly_plan"]), 12)
                    self.assertEqual(
                        requirements["monthly_plan"][3],
                        {
                            "month": 4,
                            "expanded": 7,
                            "news": 5,
                            "rubrics": 1,
                            "total": 13,
                        },
                    )
                    self.assertEqual(requirements["monthly_plan"][6]["rubrics"], 0)
                    doc = client.post(
                        "/v1/assessment/document",
                        headers={"content-type": DOCX_MIME},
                        content=(MATERIALS / "Эфирная_справка.docx").read_bytes(),
                    )
                    self.assertEqual(doc.status_code, 200, doc.text)
                    payload = {
                        "name": "Апрель",
                        "requirements_id": requirements["id"],
                        "text": doc.json()["text"],
                    }
                    missing = client.post(
                        "/v1/broadcast-reviews",
                        json={
                            **payload,
                            "requirements_id": requirements["id"] + 1,
                        },
                    )
                    self.assertEqual(missing.status_code, 404)
                    response = client.post("/v1/broadcast-reviews", json=payload)
                    self.assertEqual(response.status_code, 201, response.text)
                    review = response.json()
                    self.assertEqual(review["material_count"], 13)
                    self.assertEqual(review["requirements"]["id"], requirements["id"])
                    for row in review["result"]["rows"]:
                        self.assertEqual([c["kind"] for c in row["checks"]], ["duration", "theme"])
                        self.assertEqual(row["status"], "match")
                    self.assertEqual(calls[0], "json_schema")
                    self.assertEqual(set(calls[1:]), {"json_object"})

            with TestClient(create_app(settings)) as client:
                saved = client.get("/v1/requirements").json()
                self.assertEqual([(r["name"], r["year"]) for r in saved], [("Новости края", 2026)])
                self.assertEqual(
                    client.get(f"/v1/requirements/{requirements['id']}").json(), requirements
                )
                history = client.get("/v1/broadcast-reviews").json()
                self.assertEqual(history[0]["requirements"]["id"], requirements["id"])
                self.assertEqual(client.get(f"/v1/broadcast-reviews/{review['id']}").json(), review)
                self.assertEqual(client.get("/").url.path, "/projects")
                self.assertEqual(client.get("/chat").url.path, "/projects")
                self.assertEqual(client.post("/v1/chat", json={}).status_code, 404)
                self.assertNotIn("/v1/chat", client.get("/openapi.json").json()["paths"])
                project_path = f"/projects/{requirements['id']}"
                note_path = f"{project_path}/notes/{review['id']}"
                for page in (
                    "/projects",
                    project_path,
                    f"{project_path}/description",
                    f"{note_path}/compliance",
                    f"{note_path}/materials",
                    "/requirements",
                    "/broadcast-reviews",
                    "/materials",
                ):
                    response = client.get(page)
                    self.assertEqual(response.status_code, 200)
                    self.assertIn('href="/projects"', response.text)
                    self.assertNotIn('href="/chat"', response.text)
