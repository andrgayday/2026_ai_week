import re

from src.domain.assessment import (
    AssessmentCheck,
    AssessmentCheckFinding,
    AssessmentReference,
    ReportMaterial,
)
from src.domain.duration import asserts_duration

_BOILERPLATE = re.compile(
    r"^(?:(?:расширенный|информационный)\s+(?:видео)?материал"
    r"|рубрика\s+программы(?:\s+«[^»]+»)?|сюжет)"
    r"(?:\s+по\s+(?:текущим|актуальным)\s+событиям\s+и\s+темам)?"
    r"(?:\s*[.:—-]\s*|\s+|$)",
    re.IGNORECASE,
)
_PLACEHOLDERS = {
    "заглушка",
    "тут будет описание",
    "здесь будет описание",
    "тестовый сюжет",
    "тестовый материал",
    "тестовая запись",
    "описание нужно заполнить",
}
_EMPTY = {
    "без описания",
    "описание отсутствует",
    "нет описания",
    "не указано",
    "тест",
    "новости",
    "событие",
    "актуальное событие",
    "мероприятие",
    "общая информация",
}
_WORD = re.compile(r"[^\W_]+")


def _words(text: str) -> str:
    return " ".join(_WORD.findall(text.casefold()))


def theme_subject(description: str) -> str:
    return _BOILERPLATE.sub("", description.strip(), count=1)


def _source_excerpt(subject: str, candidate: str) -> str:
    expected = _WORD.findall(candidate.casefold())
    if not expected or not any(word.isalpha() for word in expected):
        return ""
    tokens = list(_WORD.finditer(subject))
    words = [token.group().casefold() for token in tokens]
    for start in range(len(words) - len(expected) + 1):
        end = start + len(expected)
        if words[start:end] == expected:
            return subject[tokens[start].start() : tokens[end - 1].end()]
    return ""


def _insufficient(reason: str, references: list[AssessmentReference]) -> AssessmentCheck:
    return AssessmentCheck(
        kind="theme", status="insufficient", reason=reason, references=references
    )


def theme_check(
    material: ReportMaterial,
    claim: AssessmentCheckFinding | None,
    scope: dict[str, AssessmentReference],
) -> AssessmentCheck:
    subject = theme_subject(material.description)
    normalized = _words(subject)
    if normalized in _PLACEHOLDERS or normalized.startswith("lorem ipsum"):
        return AssessmentCheck(
            kind="theme",
            status="mismatch",
            reason="Вместо содержания сюжета в описании указана заглушка.",
            references=[],
            evidence=subject,
        )
    if normalized in _EMPTY or not any(char.isalpha() for char in normalized):
        return _insufficient("В справке нет содержательного описания темы.", [])
    if not scope:
        return _insufficient("В проекте не указаны цели или задачи для проверки темы.", [])
    if claim is None:
        return _insufficient("Модель не вернула однозначный вывод о связи с проектом.", [])

    references = [scope[key] for key in dict.fromkeys(claim.reference_ids) if key in scope]
    if asserts_duration(claim.reason):
        return _insufficient("Оценка связи с проектом требует сведений о теме сюжета.", references)
    if claim.status == "insufficient":
        return _insufficient(claim.reason, references)

    evidence = _source_excerpt(subject, claim.evidence)
    if not evidence:
        return _insufficient("Нет подтверждающего фрагмента описания для оценки темы.", references)
    if claim.status == "match" and not references:
        return _insufficient("Не указана цель или задача, с которой связан сюжет.", [])

    return AssessmentCheck(
        kind="theme",
        status=claim.status,
        reason=claim.reason,
        references=references,
        evidence=evidence,
    )
