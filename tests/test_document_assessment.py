import json
import unittest
from unittest.mock import AsyncMock

from src.domain.criteria import CriteriaList, Criterion, ProjectStatement
from src.domain.exceptions import ModelUpstreamError
from src.domain.services.assessment import AssessmentService
from src.infrastructure.broadcast_report import read_broadcast_materials
from src.infrastructure.yandex.assessment import YandexAssessmentAgent
from src.infrastructure.yandex.client import YandexChatModel


class DocumentAssessmentTests(unittest.IsolatedAsyncioTestCase):
    async def test_preserves_valid_checks_in_partially_malformed_flat_response(self) -> None:
        client = AsyncMock(spec=YandexChatModel)
        client.complete_json.return_value = json.dumps(
            {
                "results": [
                    {
                        "material_id": " m001 ",
                        "kind": "theme",
                        "status": "match",
                        "reason": "Ремонт школ связан с развитием региона.",
                        "reference_id": "G001",
                        "evidence": "Ремонт школ",
                    },
                    {"material_id": "M001", "kind": "theme", "status": "unknown"},
                    {
                        "material_id": "M002",
                        "kind": "theme",
                        "status": "insufficient",
                        "reason": "Тема не раскрыта.",
                    },
                    {"material_id": "M999", "kind": "none"},
                ]
            }
        )
        project = CriteriaList(
            criteria=[
                Criterion(
                    id="C001",
                    target="material",
                    requirement="Новостная тема.",
                    source_quote="Новостная тема.",
                )
            ],
            goals=[ProjectStatement(id="G001", text="Развитие региона.", source_quote="Развитие")],
        )
        materials = read_broadcast_materials(
            "№\tТема сюжета\tХронометраж\n1\tРемонт школ\t3.04\n2\tВторой материал\t2.47"
        )

        result = await AssessmentService(YandexAssessmentAgent(client)).assess(project, materials)

        self.assertEqual([row.status for row in result.rows], ["partial", "theme_unconfirmed"])
        self.assertEqual(result.rows[0].checks[-1].references[0].id, "G001")
        self.assertEqual(result.rows[1].checks[-1].reason, "Тема не раскрыта.")
        client.complete_structured.assert_not_called()

    async def test_retries_unusable_json_with_flat_schema(self) -> None:
        client = AsyncMock(spec=YandexChatModel)
        client.complete_json.return_value = '{"results": "unexpected"}'
        client.complete_structured.return_value = (
            '```json\n{"results":[{"material_id":"M001","kind":"theme","status":"match",'
            '"reason":"Тема подходит.","reference_ids":"G001","evidence":"Школы"}]}\n```'
        )
        project = CriteriaList(
            criteria=[],
            goals=[ProjectStatement(id="G001", text="Развитие региона.", source_quote="Развитие")],
        )
        materials = read_broadcast_materials("№\tТема сюжета\tХронометраж\n1\tШколы\t3.04")

        result = await AssessmentService(YandexAssessmentAgent(client)).assess(project, materials)

        client.complete_structured.assert_awaited_once()
        schema = client.complete_structured.await_args.args[3]
        self.assertEqual(
            schema["properties"]["results"]["items"]["properties"]["reference_ids"]["type"],
            "string",
        )
        self.assertEqual(result.rows[0].status, "partial")
        self.assertEqual(result.rows[0].checks[-1].references[0].id, "G001")

    async def test_preserves_duration_when_recovery_request_fails(self) -> None:
        client = AsyncMock(spec=YandexChatModel)
        client.complete_json.return_value = "Не JSON."
        client.complete_structured.side_effect = ModelUpstreamError("Яндекс отклонил формат.")
        project = CriteriaList(
            criteria=[
                Criterion(
                    id="C011",
                    target="material",
                    requirement="Хронометраж не менее 2:20.",
                    source_quote="Хронометраж не менее 2 минут 20 секунд.",
                )
            ],
            goals=[ProjectStatement(id="G001", text="Развитие региона.", source_quote="Развитие")],
        )
        materials = read_broadcast_materials("№\tТема сюжета\tХронометраж\n1\tШколы\t3.04")

        result = await AssessmentService(YandexAssessmentAgent(client)).assess(project, materials)

        client.complete_structured.assert_awaited_once()
        self.assertEqual(
            [(check.kind, check.status) for check in result.rows[0].checks],
            [("duration", "match"), ("theme", "insufficient")],
        )
        self.assertEqual(result.rows[0].status, "theme_unconfirmed")

    async def test_retains_every_material_and_rejects_unsupported_decisions(self) -> None:
        client = AsyncMock(spec=YandexChatModel)
        client.complete_json.return_value = json.dumps(
            {
                "results": [
                    {
                        "material_id": "M002",
                        "checks": [
                            {
                                "kind": "theme",
                                "status": "match",
                                "reason": "Фестиваль связан с развитием региона.",
                                "reference_ids": ["G001"],
                                "evidence": "Фестиваль",
                            }
                        ],
                    },
                    {
                        "material_id": "M001",
                        "checks": [
                            {
                                "kind": "theme",
                                "status": "mismatch",
                                "reason": "Основание отсутствует.",
                                "reference_ids": ["C002"],
                            }
                        ],
                    },
                ]
            }
        )
        criteria = CriteriaList(
            criteria=[
                Criterion(
                    id="C001",
                    target="material",
                    requirement="Длительность от 2 минут.",
                    source_quote="От 2 минут.",
                ),
                Criterion(
                    id="C002",
                    target="batch",
                    requirement="Общий объём — 40 материалов.",
                    source_quote="40 материалов.",
                ),
            ],
            goals=[ProjectStatement(id="G001", text="Развитие региона.", source_quote="Развитие")],
            tasks=[ProjectStatement(id="T001", text="Рассказать о школах.", source_quote="Школы")],
            omitted_count=1,
        )
        text = (
            "Апрель 2026 года.\n№\tТема сюжета\tХронометраж\n"
            "1\tПервый материал\t1.20\n2\tФестиваль\t2.29\n3\tТретий материал\t3.30"
        )
        materials = read_broadcast_materials(text)

        result = await AssessmentService(YandexAssessmentAgent(client)).assess(criteria, materials)

        self.assertEqual([row.material.id for row in result.rows], ["M001", "M002", "M003"])
        self.assertEqual(
            [row.status for row in result.rows], ["mismatch", "match", "theme_unconfirmed"]
        )
        self.assertEqual(result.rows[1].material.evidence, text.splitlines()[3])
        self.assertEqual(result.rows[1].material.duration_seconds, 149)
        self.assertEqual([item.id for item in result.rows[1].references], ["C001", "G001"])
        agent_input = json.loads(client.complete_json.await_args.args[1])
        self.assertEqual(set(agent_input), {"goals", "tasks", "materials"})
        self.assertEqual(
            agent_input["materials"][0], {"material_id": "M001", "subject": "Первый материал"}
        )
        self.assertEqual(agent_input["tasks"][0]["id"], "T001")
        self.assertEqual(result.omitted_criteria_count, 1)

    async def test_report_durations_use_integer_comparisons_and_material_type(self) -> None:
        client = AsyncMock(spec=YandexChatModel)
        criteria = CriteriaList(
            criteria=[
                Criterion(
                    id="C011",
                    target="material",
                    requirement="Хронометраж расширенного видеоматериала — не менее 140 секунд.",
                    source_quote="Хронометраж расширенного видеоматериала — не менее 2 минут 20 секунд.",
                ),
                Criterion(
                    id="C012",
                    target="material",
                    requirement="Хронометраж информационного материала — не менее 1:10.",
                    source_quote="Хронометраж информационного материала — не менее 1 минуты 10 секунд.",
                ),
            ],
        )
        materials = read_broadcast_materials(
            "№\tТема сюжета\tХронометраж\n"
            "5\tРасширенный видеоматериал. Ремонт школ\t2.36\n"
            "6\tРасширенный видеоматериал. Фестиваль\t2.29\n"
            "7\tРасширенный видеоматериал. Ровно порог\t2.20\n"
            "8\tРасширенный видеоматериал. Короче порога\t2.19\n"
            "9\tИнформационный видеоматериал. Ровно порог\t1.10"
        )
        result = await AssessmentService(YandexAssessmentAgent(client)).assess(criteria, materials)
        self.assertEqual(
            [row.checks[0].status for row in result.rows],
            ["match", "match", "match", "mismatch", "match"],
        )
        self.assertIn(
            "2:36 (156 с) соответствует требованию не менее 2:20 (140 с)", result.rows[0].reason
        )
        self.assertIn(
            "2:29 (149 с) соответствует требованию не менее 2:20 (140 с)", result.rows[1].reason
        )
        self.assertEqual([item.id for item in result.rows[-1].references], ["C012"])
        client.complete_json.assert_not_called()

    async def test_ignores_model_duration_claim_even_with_qualitative_reference(self) -> None:
        client = AsyncMock(spec=YandexChatModel)
        client.complete_json.return_value = json.dumps(
            {
                "results": [
                    {
                        "material_id": "M001",
                        "checks": [
                            {
                                "kind": "theme",
                                "status": "mismatch",
                                "reason": "Хронометраж 149 секунд меньше 140 секунд.",
                                "reference_ids": ["G001"],
                            }
                        ],
                    }
                ],
            }
        )
        criteria = CriteriaList(
            criteria=[
                Criterion(
                    id="C011",
                    target="material",
                    requirement="Хронометраж расширенного материала — не менее 2:20.",
                    source_quote="Хронометраж расширенного материала — не менее 2 минут 20 секунд.",
                )
            ],
            goals=[ProjectStatement(id="G001", text="Развитие региона.", source_quote="Развитие")],
        )
        materials = read_broadcast_materials(
            "№\tТема сюжета\tХронометраж\n6\tРасширенный материал. Фестиваль\t2.29"
        )

        result = await AssessmentService(YandexAssessmentAgent(client)).assess(criteria, materials)

        self.assertEqual(result.rows[0].status, "theme_unconfirmed")
        self.assertIn(
            "2:29 (149 с) соответствует требованию не менее 2:20 (140 с)", result.rows[0].reason
        )
        self.assertNotIn("меньше 140 секунд", result.rows[0].reason)

    async def test_preserves_passed_duration_and_failed_theme_in_same_material(self) -> None:
        client = AsyncMock(spec=YandexChatModel)
        client.complete_json.return_value = json.dumps(
            {
                "results": [
                    {
                        "material_id": "M001",
                        "checks": [
                            {
                                "kind": "criterion",
                                "status": "insufficient",
                                "reason": "В справке не указана часть выпуска.",
                                "reference_ids": ["C002"],
                            },
                            {
                                "kind": "theme",
                                "status": "mismatch",
                                "reason": "В описании реклама магазина за пределами региона; связи со школами нет.",
                                "reference_ids": [],
                                "evidence": "Реклама магазина",
                            },
                        ],
                    }
                ]
            }
        )
        project = CriteriaList(
            criteria=[
                Criterion(
                    id="C001",
                    target="material",
                    requirement="Хронометраж расширенного материала — не менее 2:20.",
                    source_quote="Хронометраж расширенного материала — не менее 2 минут 20 секунд.",
                ),
                Criterion(
                    id="C002",
                    target="material",
                    requirement="Материал выходит в первой части выпуска.",
                    source_quote="В первой части выпуска.",
                ),
            ],
            goals=[ProjectStatement(id="G001", text="Развитие региона.", source_quote="Развитие")],
            tasks=[ProjectStatement(id="T001", text="Рассказать о школах.", source_quote="Школы")],
        )
        materials = read_broadcast_materials(
            "№\tТема сюжета\tХронометраж\n5\tРасширенный материал. Реклама магазина.\t2.36"
        )

        (row,) = (
            await AssessmentService(YandexAssessmentAgent(client)).assess(project, materials)
        ).rows

        self.assertEqual(row.status, "mismatch")
        self.assertEqual(
            [
                (check.kind, check.status, [item.id for item in check.references])
                for check in row.checks
            ],
            [
                ("duration", "match", ["C001"]),
                ("theme", "mismatch", []),
            ],
        )
        self.assertIn("156 с", row.checks[0].reason)

    async def test_keeps_only_thematic_findings_when_formal_claims_are_present(self) -> None:
        client = AsyncMock(spec=YandexChatModel)
        client.complete_json.return_value = json.dumps(
            {
                "results": [
                    {
                        "material_id": "M001",
                        "checks": [
                            {
                                "kind": "theme",
                                "status": "match",
                                "reason": "Туризм связан с развитием региона.",
                                "reference_ids": [" g001 ", "C999"],
                                "evidence": "Туризм",
                            },
                            {
                                "kind": "criterion",
                                "status": "match",
                                "reason": "Описание подтверждает новостную тему.",
                                "reference_ids": ["C001", "C999"],
                            },
                            {
                                "kind": "criterion",
                                "status": "mismatch",
                                "reason": "Неподтверждённая ссылка.",
                                "reference_ids": ["C999"],
                            },
                        ],
                    },
                    {
                        "material_id": "M002",
                        "checks": [
                            {
                                "kind": "theme",
                                "status": "match",
                                "reason": "Тема соответствует задачам проекта.",
                                "reference_ids": ["G001", "G999"],
                                "evidence": "Фестиваль",
                            },
                            {
                                "kind": "criterion",
                                "status": "insufficient",
                                "reason": "Не указана часть выпуска.",
                                "reference_ids": ["C002"],
                            },
                        ],
                    },
                ],
            }
        )
        project = CriteriaList(
            criteria=[
                Criterion(
                    id="C001",
                    target="material",
                    requirement="Новостная тема.",
                    source_quote="Новостной сюжет.",
                ),
                Criterion(
                    id="C002",
                    target="material",
                    requirement="Первая часть выпуска.",
                    source_quote="Первая часть выпуска.",
                ),
                Criterion(
                    id="C011",
                    target="material",
                    requirement="Хронометраж не менее 2:20.",
                    source_quote="Хронометраж не менее 2 минут 20 секунд.",
                ),
            ],
            goals=[ProjectStatement(id="G001", text="Развитие региона.", source_quote="Развитие")],
        )
        materials = read_broadcast_materials(
            "№\tТема сюжета\tХронометраж\n1\tТуризм\t3.04\n2\tФестиваль\t2.47"
        )

        result = await AssessmentService(YandexAssessmentAgent(client)).assess(project, materials)

        self.assertEqual([row.status for row in result.rows], ["match", "match"])
        for row in result.rows:
            self.assertEqual([check.kind for check in row.checks], ["duration", "theme"])
        self.assertEqual(
            [reference.id for reference in result.rows[0].checks[-1].references], ["G001"]
        )

    async def test_ignores_airtime_grid_requirements_for_individual_materials(self) -> None:
        client = AsyncMock(spec=YandexChatModel)
        client.complete_json.return_value = json.dumps(
            {
                "results": [
                    {
                        "material_id": "M001",
                        "kind": "theme",
                        "status": "match",
                        "reason": "Модернизация объектов относится к развитию здравоохранения.",
                        "reference_ids": "G001",
                        "evidence": "Модернизация медицинских объектов",
                    },
                ]
            }
        )
        project = CriteriaList(
            criteria=[
                Criterion(
                    id="C002",
                    target="material",
                    requirement="Хронометраж информационного материала — не менее 1:10.",
                    source_quote="Хронометраж информационного материала — не менее 1:10.",
                ),
                Criterion(
                    id="C007",
                    target="schedule",
                    requirement="Распределение материалов в течение месяца согласуется заранее.",
                    source_quote="Распределение материалов в течение месяца согласуется заранее.",
                ),
                Criterion(
                    id="C008",
                    target="schedule",
                    requirement="Общий хронометраж материалов в месяц — не менее 30 минут.",
                    source_quote="Общий хронометраж материалов в месяц — не менее 30 минут.",
                ),
                Criterion(
                    id="C009",
                    target="material",
                    requirement="Суммарная длительность всех материалов — не менее 20 минут.",
                    source_quote="Суммарная длительность всех материалов — не менее 20 минут.",
                ),
            ],
            goals=[
                ProjectStatement(
                    id="G001", text="Развитие здравоохранения.", source_quote="Развитие"
                )
            ],
        )
        materials = read_broadcast_materials(
            "№\tТема сюжета\tХронометраж\n"
            "12\tИнформационный видеоматериал. Модернизация медицинских объектов\t1.54"
        )

        (row,) = (
            await AssessmentService(YandexAssessmentAgent(client)).assess(project, materials)
        ).rows

        self.assertEqual(row.status, "match")
        self.assertEqual(
            [(c.kind, c.status) for c in row.checks], [("duration", "match"), ("theme", "match")]
        )
        self.assertIn("1:54 (114 с) соответствует требованию не менее 1:10 (70 с)", row.reason)
        self.assertEqual([item.id for item in row.references], ["C002", "G001"])
        agent_input = json.loads(client.complete_json.await_args.args[1])
        self.assertEqual(
            agent_input["materials"],
            [{"material_id": "M001", "subject": "Модернизация медицинских объектов"}],
        )

    def test_reads_markdown_copy_with_description_and_first_broadcast(self) -> None:
        text = (
            "| № | Тема | Краткое описание | Дата выхода | Хронометраж |\n"
            "| --- | --- | --- | --- | --- |\n"
            "| 8 | Интервью | Дороги \\| мосты | 30.04.2026 Повтор 01.05.2026 | 3.04 |"
        )
        (material,) = read_broadcast_materials(text)
        self.assertEqual(material.number, "8")
        self.assertEqual(material.description, "Интервью Дороги | мосты")
        self.assertEqual(material.broadcast_date, "30.04.2026")
        self.assertEqual(material.duration, "3:04")
