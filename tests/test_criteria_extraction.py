import json
import unittest
from unittest.mock import AsyncMock

from src.domain.exceptions import ModelUpstreamError
from src.domain.services.criteria import CriteriaService
from src.infrastructure.yandex.client import YandexChatModel
from src.infrastructure.yandex.criteria import YandexCriteriaAgent


class CriteriaCitationTests(unittest.IsolatedAsyncioTestCase):
    async def test_copies_original_fragments_and_keeps_results_with_valid_references(self) -> None:
        original = "Сроки. До 15 декабря включительно.\r\n\r\nмарт\r\n7\t5\t1\t13\r\nапрель"
        client = AsyncMock(spec=YandexChatModel)
        client.complete_structured.return_value = json.dumps(
            {
                "criteria": [
                    {
                        "target": "schedule",
                        "requirement": "Срок истекает 15 декабря.",
                        "source_start": 2,
                        "source_end": 2,
                    },
                    {
                        "target": "schedule",
                        "requirement": "В марте выходит 13 материалов.",
                        "source_start": 3,
                        "source_end": 4,
                    },
                    {
                        "target": "schedule",
                        "requirement": "Цитата за пределами документа.",
                        "source_start": 6,
                        "source_end": 6,
                    },
                ],
                "goals": [{"text": "Выпуск к декабрю", "source_start": 2, "source_end": 2}],
                "tasks": [
                    {"text": "Запланировать выпуск в апреле", "source_start": 5, "source_end": 5}
                ],
            }
        )

        result = await CriteriaService(YandexCriteriaAgent(client)).collect(original)

        annotated = client.complete_structured.await_args.args[2]
        self.assertEqual(
            annotated,
            "[1] Сроки.\n[2] До 15 декабря включительно.\n[3] март\n[4] 7\t5\t1\t13\n[5] апрель",
        )
        self.assertEqual(result.omitted_count, 1)
        self.assertEqual(
            [(item.id, item.source_quote) for item in result.goals],
            [("G001", "До 15 декабря включительно.")],
        )
        self.assertEqual(
            [(item.id, item.source_quote) for item in result.tasks], [("T001", "апрель")]
        )
        self.assertEqual(
            [criterion.source_quote for criterion in result.criteria],
            ["До 15 декабря включительно.", "март\r\n7\t5\t1\t13"],
        )

    async def test_reports_invalid_references_instead_of_an_empty_result(self) -> None:
        client = AsyncMock(spec=YandexChatModel)
        client.complete_structured.return_value = json.dumps(
            {
                "criteria": [
                    {
                        "target": "schedule",
                        "requirement": "Срок завершается в декабре.",
                        "source_start": 2,
                        "source_end": 1,
                    }
                ],
                "goals": [],
                "tasks": [],
            }
        )

        with self.assertRaisesRegex(ModelUpstreamError, "неверные фрагменты"):
            await CriteriaService(YandexCriteriaAgent(client)).collect(
                "Сроки. До 15 декабря включительно."
            )
