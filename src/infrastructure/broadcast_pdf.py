import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from statistics import median_low
from tempfile import TemporaryFile

from src.domain.duration import parse_duration_seconds

_HEADER_FIELDS = (
    re.compile(r"№|\bномер\b", re.IGNORECASE),
    re.compile(r"\b(?:тема|описание|название|наименование)\b", re.IGNORECASE),
    re.compile(r"\bдата\b", re.IGNORECASE),
    re.compile(r"\bвремя\b", re.IGNORECASE),
    re.compile(r"\b(?:хронометраж|длительность)\b", re.IGNORECASE),
)
_ROW_NUMBER = re.compile(r"^[ ]*(\d{1,4})[.)]?[ ]{2,}")
_DATE = re.compile(r"(?<!\d)\d{1,2}\.\d{1,2}\.\d{4}(?![.\w])")
_DATE_CELL = re.compile(
    r"(?<!\w)повто[р�](?!\w)|(?<!\w)[\w�]{1,2}\.[\w�]{1,2}\.[\w�.]{2,9}(?!\w)",
    re.IGNORECASE,
)
_TIME = re.compile(r"(?<!\d)\d{1,2}:[0-5]\d(?!\d)")
_TIME_CELL = re.compile(r"(?<!\w)([!ilI]?\d|\d{2}):([0-5]\d)(?!\w)")
_DURATION = re.compile(r"(?<![\d.])(?:\d{1,2}:)?\d{1,3}[.:]\d{2}(?![.\d])")
_TOTAL = re.compile(r"^\s*(?:общее\s+количество|итого|всего)\b", re.IGNORECASE)
_NOISY_WORD = re.compile(r"�|[а-яё]\d+[а-яё]|[а-яё][;:][а-яёd]", re.IGNORECASE)
_MAX_PAGES = 20
_MAX_LAYOUT_BYTES = 500_000
_HEADER = ["№ п.п.", "Тема сюжета", "Дата выхода сюжета", "Время выхода", "Хронометраж"]


@dataclass
class _Row:
    number: str
    topic: list[str] = field(default_factory=list)
    dates: list[str] = field(default_factory=list)
    times: list[str] = field(default_factory=list)
    duration: str = ""
    damaged_topic: bool = False


def _column_edge(lines: list[str], pattern: re.Pattern[str], header: int) -> int:
    positions = [
        match.start()
        for line in lines
        for match in pattern.finditer(line)
        if abs(header - match.start()) <= 7
    ]
    return median_low(positions) - 1 if positions else header - 3


def _valid_date(value: str) -> bool:
    if not _DATE.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%d.%m.%Y")
    except ValueError:
        return False
    return True


def _append_fields(
    row: _Row, line: str, topic_start: int, date_start: int, time_start: int, duration_start: int
) -> None:
    date_token = _DATE_CELL.search(line, max(topic_start, date_start - 1), time_start)
    if date_token is not None:
        date_start = date_token.start()
    topic = line[topic_start:date_start]
    row.damaged_topic |= bool(_NOISY_WORD.search(topic))
    for word in re.sub(r"_{2,}", " ", topic).split():
        if word == "�" or (
            re.search(r"[_.:=\\-]{3,}", word) and not re.search(r"[а-яё]", word, re.IGNORECASE)
        ):
            continue
        row.topic.append(word)
    row.dates.extend(
        "Повтор" if value.casefold().startswith("повто") else value
        for value in _DATE_CELL.findall(line[date_start:time_start])
    )
    for hours, minutes in _TIME_CELL.findall(line[time_start:duration_start]):
        if not hours[0].isdigit():
            hours = "1" + hours[1:]
        if int(hours) < 24:
            row.times.append(f"{hours}:{minutes}")
    if not row.duration:
        for match in _DURATION.finditer(line[duration_start:]):
            if parse_duration_seconds(match[0]) is not None:
                row.duration = match[0]
                break


def _move_leading_fields(
    previous: list[str],
    following: list[str],
    topic_start: int,
    date_start: int,
    time_start: int,
    duration_start: int,
) -> None:
    # A skewed scan can place the next row's first values above its number.
    opening = following[0]
    if _DURATION.search(opening[duration_start:]):
        return
    for index in range(len(previous) - 1, 0, -1):
        line = previous[index]
        if re.search(r"[а-яё]", line[topic_start:date_start], re.IGNORECASE):
            return
        has_date = _DATE.search(line[date_start:time_start])
        has_time = _TIME_CELL.search(line[time_start:duration_start])
        if _DURATION.search(line[duration_start:]):
            if (has_date and _DATE_CELL.search(opening[date_start:time_start])) or (
                has_time and _TIME_CELL.search(opening[time_start:duration_start])
            ):
                return
            if any(_DURATION.search(earlier[duration_start:]) for earlier in previous[:index]):
                following.insert(1, previous.pop(index))
            return
        if has_date or has_time:
            return


def _parse_layout(layout: str) -> tuple[str, list[str]]:
    lines = layout.splitlines()
    header_line = None
    for index, line in enumerate(lines):
        matches = [pattern.search(line) for pattern in _HEADER_FIELDS]
        columns = [match.start() for match in matches if match]
        if len(columns) == len(_HEADER_FIELDS) and columns == sorted(set(columns)):
            header_line = index
            break
    if header_line is None:
        raise ValueError(
            "В PDF не найдена таблица с номерами, темами, датами, временем и хронометражем. "
            "Для скана без текстового слоя сначала выполните распознавание текста."
        )

    number_header, _, date_header, time_header, duration_header = columns
    body = lines[header_line + 1 :]
    date_start = _column_edge(body, _DATE, date_header)
    time_start = _column_edge(body, _TIME, time_header)
    duration_start = _column_edge(body, _DURATION, duration_header)
    anchors = [
        match
        for line in body
        if (match := _ROW_NUMBER.match(line)) and abs(match.start(1) - number_header) <= 5
    ]
    if not anchors or not number_header < date_start < time_start < duration_start:
        raise ValueError("Не удалось восстановить строки таблицы из PDF.")
    topic_start = min(match.end() for match in anchors)
    groups: list[tuple[str, list[str]]] = []
    summary = ""
    for index, line in enumerate(body):
        if _TOTAL.match(line):
            summary = " ".join(line.split())
            if index + 1 < len(body) and body[index + 1].lstrip().startswith("("):
                summary += " " + " ".join(body[index + 1].split())
            break
        if all(pattern.search(line) for pattern in _HEADER_FIELDS):
            continue
        match = _ROW_NUMBER.match(line)
        if match and abs(match.start(1) - number_header) <= 5:
            groups.append((match[1], []))
        if groups and line.strip().casefold() not in {"п.п.", "выхода", "сюжета"}:
            groups[-1][1].append(line)

    fields = (topic_start, date_start, time_start, duration_start)
    for (_, previous), (_, following) in zip(groups, groups[1:]):
        _move_leading_fields(previous, following, *fields)
    rows = []
    for number, group in groups:
        row = _Row(number=number)
        for line in group:
            _append_fields(row, line, *fields)
        rows.append(row)

    warnings = []
    uncertain_dates = [
        row.number for row in rows
        if any(not _valid_date(value) for value in row.dates if value.casefold() != "повтор")
        or sum(_valid_date(value) for value in row.dates) < 1 + sum(
            value.casefold() == "повтор" for value in row.dates
        )
    ]
    uncertain_topics = [row.number for row in rows if row.damaged_topic or not row.topic]
    uncertain_times = [row.number for row in rows if not row.times]
    uncertain_durations = [row.number for row in rows if not row.duration]
    for field_name, numbers in [
        ("даты", uncertain_dates),
        ("темы", uncertain_topics),
        ("время выхода", uncertain_times),
        ("хронометраж", uncertain_durations),
    ]:
        if numbers:
            warnings.append(f"Проверьте {field_name} в строках № {', '.join(numbers)}.")
    total = re.search(r":\s*(\d+)\b", summary)
    if total and int(total[1]) != len(rows):
        warnings.append("Число извлечённых строк расходится с итогом в PDF.")

    result = ["\t".join(_HEADER)]
    result.extend(
        "\t".join([
            row.number, " ".join(row.topic), " ".join(row.dates), " ".join(row.times), row.duration,
        ])
        for row in rows
    )
    if summary:
        result.append(summary)
    return "\n".join(result), warnings


def extract_broadcast_pdf(data: bytes) -> tuple[str, list[str]]:
    with TemporaryFile() as output:
        try:
            subprocess.run(
                [
                    "pdftotext", "-layout", "-fixed", "6", "-enc", "UTF-8",
                    "-l", str(_MAX_PAGES + 1), "-", "-",
                ],
                input=data, stdout=output, stderr=subprocess.DEVNULL, check=True, timeout=15,
            )
        except subprocess.CalledProcessError as exc:
            raise ValueError("Не удалось прочитать PDF.") from exc
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Не удалось извлечь таблицу из PDF за отведённое время.") from exc
        output.seek(0)
        raw = output.read(_MAX_LAYOUT_BYTES + 1)
    if len(raw) > _MAX_LAYOUT_BYTES or raw.count(b"\f") > _MAX_PAGES:
        raise ValueError("PDF содержит слишком много страниц или текста.")
    return _parse_layout(raw.decode("utf-8", errors="replace"))
