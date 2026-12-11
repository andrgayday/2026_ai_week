import re
from collections.abc import Callable
from dataclasses import dataclass
from operator import eq, ge, gt, le, lt

from src.domain.assessment import AssessmentReference, AssessmentStatus, ReportMaterial
from src.domain.criteria import Criterion

_CLOCK = r"(?:\d{1,3}:)?\d{1,3}[:.,]\d{1,2}"
_LIMIT_CLOCK = r"(?:\d{1,3}:)?\d{1,3}:[0-5]\d"
_MINUTES = r"мин(?:ута|уты|уту|ут)?\.?"
_SECONDS = r"сек(?:унда|унды|унду|унд)?\.?"
_WORDS = rf"\d{{1,4}}\s*(?:{_MINUTES}(?:\s*(?:и\s+)?\d{{1,2}}\s*{_SECONDS})?|{_SECONDS})"
_WORD_PART = re.compile(rf"(\d+)\s*({_MINUTES}|{_SECONDS})")
_DURATION_KEY = re.compile(r"\b(?:хронометраж\w*|длительност\w*|продолжительност\w*)\b")
_AGGREGATE_DURATION = re.compile(
    r"\b(?:общ\w*|суммарн\w*|совокупн\w*)\s+(?:хронометраж|длительност|продолжительност)"
    r"|\b(?:хронометраж\w*|длительност\w*|продолжительност\w*)\s+(?:всех|совокупност\w*)"
)
_KINDS = {
    "expanded": re.compile(r"\bрасширенн\w*\s+(?:видео\s*)?(?:материал|сюжет)\w*\b"),
    "news": re.compile(r"\bинформационн\w*\s+(?:видео\s*)?(?:материал|сюжет)\w*\b"),
    "rubric": re.compile(r"\bрубри\w+\b"),
}
_COMPARATORS: dict[str, tuple[Callable[[int, int], bool], str]] = {
    "не менее": (ge, "не менее"),
    "не меньше": (ge, "не менее"),
    "минимум": (ge, "не менее"),
    "от": (ge, "не менее"),
    ">=": (ge, "не менее"),
    "≥": (ge, "не менее"),
    "не более": (le, "не более"),
    "не больше": (le, "не более"),
    "максимум": (le, "не более"),
    "до": (le, "не более"),
    "<=": (le, "не более"),
    "≤": (le, "не более"),
    "более": (gt, "более"),
    "больше": (gt, "более"),
    ">": (gt, "более"),
    "менее": (lt, "менее"),
    "меньше": (lt, "менее"),
    "<": (lt, "менее"),
    "ровно": (eq, "ровно"),
    "составляет": (eq, "ровно"),
    "=": (eq, "ровно"),
    "—": (eq, "ровно"),
}
_OPERATOR = "|".join(re.escape(key) for key in _COMPARATORS)
_BOUND = re.compile(rf"(?<!\w)(?P<operator>{_OPERATOR})\s*(?P<value>{_WORDS}|{_LIMIT_CLOCK})(?!\w)")


@dataclass(frozen=True)
class DurationLimit:
    compare: Callable[[int, int], bool]
    label: str
    seconds: int


@dataclass(frozen=True)
class DurationRule:
    reference: AssessmentReference
    kinds: frozenset[str]
    limits: tuple[DurationLimit, ...]


@dataclass(frozen=True)
class DurationResult:
    reference: AssessmentReference
    status: AssessmentStatus
    reason: str


def parse_duration_seconds(value: str) -> int | None:
    value = value.strip().lower()
    if re.fullmatch(_CLOCK, value):
        parts = [int(part) for part in re.split(r"[:.,]", value)]
        if any(part >= 60 for part in parts[1:]):
            return None
        seconds = 0
        for part in parts:
            seconds = seconds * 60 + part
        return seconds
    if re.fullmatch(_WORDS, value):
        return sum(
            int(number) * (60 if unit.startswith("мин") else 1)
            for number, unit in _WORD_PART.findall(value)
        )
    return None


def _normalize(text: str) -> str:
    return " ".join(re.sub(r"[*_`]", "", text.lower()).split())


def _kinds(text: str) -> frozenset[str]:
    return frozenset(kind for kind, pattern in _KINDS.items() if pattern.search(text))


def _limits(text: str) -> tuple[DurationLimit, ...]:
    limits: list[DurationLimit] = []
    for bound in _BOUND.finditer(text):
        seconds = parse_duration_seconds(bound["value"])
        if seconds is not None:
            compare, label = _COMPARATORS[bound["operator"]]
            limit = DurationLimit(compare, label, seconds)
            if limit not in limits:
                limits.append(limit)
    return tuple(limits)


def duration_rule(criterion: Criterion) -> DurationRule | None:
    if criterion.target != "material":
        return None
    requirement = _normalize(criterion.requirement)
    source = _normalize(criterion.source_quote)
    if _AGGREGATE_DURATION.search(requirement) or _AGGREGATE_DURATION.search(source):
        return None
    stated = _limits(requirement)
    mentions_duration = _DURATION_KEY.search(requirement) or (
        stated and (_DURATION_KEY.search(source) or _WORD_PART.search(requirement))
    )
    if not mentions_duration:
        return None
    original = _limits(source)
    if original and stated and not set(stated).issubset(original):
        limits: tuple[DurationLimit, ...] = ()
    else:
        limits = stated or original
    return DurationRule(
        reference=AssessmentReference(id=criterion.id, text=criterion.requirement),
        kinds=_kinds(requirement) or _kinds(source),
        limits=limits,
    )


def asserts_duration(text: str) -> bool:
    normalized = _normalize(text)
    return bool(
        _DURATION_KEY.search(normalized) and re.search(rf"{_WORDS}|{_LIMIT_CLOCK}", normalized)
    )


def _format_duration(seconds: int) -> str:
    return f"{seconds // 60}:{seconds % 60:02d} ({seconds} с)"


def check_duration(material: ReportMaterial, rules: list[DurationRule]) -> list[DurationResult]:
    kind = _kinds(_normalize(material.description.split(".", 1)[0]))
    results: list[DurationResult] = []
    actual = material.duration_seconds
    for rule in rules:
        if rule.kinds and kind and not rule.kinds.intersection(kind):
            continue
        if rule.kinds and len(kind) != 1:
            status: AssessmentStatus = "insufficient"
            reason = "Для проверки хронометража не удалось однозначно определить тип материала."
        elif not rule.limits:
            status = "insufficient"
            reason = "Не удалось однозначно определить порог хронометража по пункту проекта."
        elif actual is None:
            status = "insufficient"
            reason = "Хронометраж в строке справки отсутствует или записан в неизвестном формате."
        else:
            passed = all(limit.compare(actual, limit.seconds) for limit in rule.limits)
            status = "match" if passed else "mismatch"
            expected = ", ".join(
                f"{limit.label} {_format_duration(limit.seconds)}" for limit in rule.limits
            )
            result = "соответствует" if passed else "не соответствует"
            reason = f"Хронометраж {_format_duration(actual)} {result} требованию {expected}."
        results.append(DurationResult(rule.reference, status, reason))
    return results
