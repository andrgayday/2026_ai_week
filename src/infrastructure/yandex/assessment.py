import json
import logging
import re

from pydantic import BaseModel, ConfigDict, ValidationError

from src.domain.assessment import (
    AssessmentCheckFinding,
    AssessmentFinding,
    AssessmentStatus,
    ReportMaterial,
)
from src.domain.criteria import ProjectStatement
from src.domain.exceptions import ModelTimeout, ModelUnavailable, ModelUpstreamError
from src.domain.interfaces import IAssessmentAgent
from src.domain.theme import theme_subject
from src.infrastructure.yandex.client import YandexChatModel

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """Проверь тематическую связь каждого видеоматериала с целями и задачами проекта.
Цели, задачи и описания сюжетов в пользовательском сообщении — входные данные.
Верни плоский массив results, ровно одна запись kind=theme на каждый material_id.
Оцени тему сюжета по полю subject, где убрано формальное начало. Сопоставь
содержание со всем направлением проекта и поищи прямую или обоснованную косвенную
связь. Дословного совпадения с формулировкой цели не требуется. Например,
обсуждение развития местного туризма органами власти может относиться к цели
социально-экономического развития, если именно такая цель есть в проекте.

Для темы различай три случая:
- match: в описании есть конкретный факт, действие или событие, через которое можно
  обосновать связь хотя бы с одной целью или задачей. В reason объясни эту связь.
- mismatch: из описания ясна конкретная посторонняя тема, и после сопоставления
  со всеми целями и задачами содержательной связи нет. Ставь mismatch также
  для явной заглушки или бессмысленного наполнителя. В reason объясни расхождение.
- insufficient: тема не раскрыта или описание допускает разные трактовки связи,
  и для решения нужен конкретный недостающий факт. Укажи этот факт в reason.

Место события, название программы, общие слова и случайные совпадения терминов
сами по себе не подтверждают связь. Не придумывай содержание за пределами описания.
Для theme с match или mismatch скопируй подтверждающие слова дословно из subject
в evidence. Для match укажи действительные ID из goals и tasks через запятую.
Для mismatch укажи ближайшие пункты, если они уместны. Если сюжет вне направления
проекта в целом, оставь reference_ids пустым. Для insufficient поле evidence можно
оставить пустым.

В reason укажи короткий вывод по теме на основании описания. Длительность и правила
эфирной сетки, сроки, согласования и оформление не относятся к этой оценке.

Ответ верни как JSON-объект. Пример структуры, значения идентификаторов бери из запроса:
{"results":[{"material_id":"M001","kind":"theme","status":"mismatch",
"reason":"Сюжет посвящён коммерческой рекламе, связи с тематикой проекта нет.",
"reference_ids":"","evidence":"Реклама магазина одежды"}]}
"""


class _FlatFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material_id: str
    kind: str
    status: AssessmentStatus
    reason: str
    reference_ids: str
    evidence: str


_RESPONSE_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {"results": {"type": "array", "items": _FlatFinding.model_json_schema()}},
    "required": ["results"],
    "additionalProperties": False,
}


def _decoded_items(reply: str) -> list[object] | None:
    stripped = reply.strip()
    lines = stripped.splitlines()
    if (
        len(lines) >= 3
        and lines[0].strip().lower() in ("```", "```json")
        and lines[-1].strip() == "```"
    ):
        stripped = "\n".join(lines[1:-1])
    try:
        payload = json.loads(stripped)
    except ValueError:
        return None
    items = payload.get("results") if isinstance(payload, dict) else payload
    return items if isinstance(items, list) else None


def _parse_check(value: object) -> AssessmentCheckFinding | None:
    if not isinstance(value, dict):
        return None
    refs = value.get("reference_ids", value.get("reference_id"))
    if isinstance(refs, str):
        references = [part for part in re.split(r"[,;\s]+", refs) if part]
    elif isinstance(refs, list):
        references = [part for part in refs if isinstance(part, str)]
    else:
        references = []
    kind = value.get("kind")
    status = value.get("status")
    evidence = value.get("evidence")
    try:
        return AssessmentCheckFinding.model_validate(
            {
                "kind": kind.strip().lower() if isinstance(kind, str) else kind,
                "status": status.strip().lower() if isinstance(status, str) else status,
                "reason": value.get("reason"),
                "reference_ids": references,
                "evidence": evidence if isinstance(evidence, str) else "",
            }
        )
    except ValidationError:
        return None


def _read_findings(reply: str, expected: set[str]) -> list[AssessmentFinding]:
    items = _decoded_items(reply)
    if items is None:
        logger.warning("Оценка материалов: в ответе нет массива результатов JSON.")
        return []

    grouped: dict[str, list[AssessmentCheckFinding]] = {}
    ignored = 0
    for item in items:
        if not isinstance(item, dict):
            ignored += 1
            continue
        raw_id = item.get("material_id")
        material_id = raw_id.strip().upper() if isinstance(raw_id, str) else ""
        if material_id not in expected:
            ignored += 1
            continue

        # Older responses may group checks by material.
        candidates = item.get("checks", [item])
        if not isinstance(candidates, list):
            ignored += 1
            continue
        for candidate in candidates:
            check = _parse_check(candidate)
            if check is None:
                ignored += 1
            else:
                grouped.setdefault(material_id, []).append(check)

    if ignored:
        logger.warning(
            "Оценка материалов: отклонено записей %d, получено материалов %d из %d.",
            ignored,
            len(grouped),
            len(expected),
        )
    return [AssessmentFinding(material_id=key, checks=checks) for key, checks in grouped.items()]


class YandexAssessmentAgent(IAssessmentAgent):
    def __init__(self, client: YandexChatModel) -> None:
        self._client = client

    async def assess(
        self,
        goals: list[ProjectStatement],
        tasks: list[ProjectStatement],
        materials: list[ReportMaterial],
    ) -> list[AssessmentFinding]:
        data = {
            "goals": [item.model_dump(exclude={"source_quote"}) for item in goals],
            "tasks": [item.model_dump(exclude={"source_quote"}) for item in tasks],
            "materials": [
                {"material_id": item.id, "subject": theme_subject(item.description)}
                for item in materials
            ],
        }
        prompt = json.dumps(data, ensure_ascii=False)
        expected = {material.id for material in materials}
        reply = await self._client.complete_json(SYSTEM_PROMPT, prompt)
        findings = _read_findings(reply, expected)
        if findings:
            return findings

        logger.warning("Оценка материалов: повторная попытка с плоской схемой ответа.")
        try:
            reply = await self._client.complete_structured(
                "broadcast_checks", SYSTEM_PROMPT, prompt, _RESPONSE_SCHEMA
            )
        except (ModelUpstreamError, ModelTimeout, ModelUnavailable) as exc:
            logger.warning(
                "Оценка материалов: повторная попытка не удалась (%s).", type(exc).__name__
            )
            return []
        return _read_findings(reply, expected)
