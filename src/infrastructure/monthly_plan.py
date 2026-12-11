import re
from collections.abc import Iterator

from src.domain.records import MonthlyPlanRow

_MONTHS = (
    "январь",
    "февраль",
    "март",
    "апрель",
    "май",
    "июнь",
    "июль",
    "август",
    "сентябрь",
    "октябрь",
    "ноябрь",
    "декабрь",
)
_COLUMNS = ("месяц", "расширенн", "информационн", "рубрик", "общ")
_YEAR = re.compile(r"\b\d{4}\b")
_CELL_GAP = re.compile(r"\t| {2,}")
_COMPACT_HEADER = re.compile(
    r"(месяц.*?)\s+(расширенн.*?)\s+(информационн.*?)\s+(рубрик.*?)\s+(общ.+)"
)
_SEPARATOR = re.compile(r"[\s|:\-]+")
_COUNT = re.compile(r"[0-9]{1,9}")


def _rows(text: str) -> Iterator[list[str]]:
    pending: list[str] = []
    for raw in text.splitlines():
        line = raw.strip().replace("*", "").casefold()
        if not line or _SEPARATOR.fullmatch(line):
            continue
        if "|" in line:
            cells = line.strip("|").split("|")
        else:
            cells = _CELL_GAP.split(line)
        if len(cells) == 1:
            header = _COMPACT_HEADER.fullmatch(line)
            if header:
                cells = list(header.groups())
            elif " " in line and line.split(maxsplit=1)[0] in _MONTHS:
                cells = line.split()
        if len(cells) > 1:
            if pending:
                yield pending
                pending = []
            yield [cell.strip() for cell in cells]
            continue
        # A Word table copied as plain text can put every cell on its own line.
        if line.startswith("месяц") or line in _MONTHS:
            if pending:
                yield pending
            pending = [line]
        elif pending and (
            line.startswith(_COLUMNS[len(pending)])
            if pending[0].startswith("месяц")
            else _COUNT.fullmatch(line)
        ):
            pending.append(line)
            if len(pending) == len(_COLUMNS):
                yield pending
                pending = []
        else:
            if pending:
                yield pending
                pending = []
            yield [line]
    if pending:
        yield pending


def read_monthly_plan(text: str, year: int) -> list[MonthlyPlanRow]:
    rows: dict[int, MonthlyPlanRow] = {}
    columns: dict[str, int] = {}
    for cells in _rows(text):
        indexes = {
            key: position
            for key in _COLUMNS
            for position, cell in enumerate(cells)
            if cell.startswith(key)
        }
        if len(indexes) == len(_COLUMNS):
            match = _YEAR.search(cells[indexes["месяц"]])
            if match and int(match.group()) != year:
                raise ValueError(f"В таблице помесячного плана указан {match.group()} год.")
            columns = indexes
            continue
        if not columns:
            continue
        month_index = columns["месяц"]
        if month_index >= len(cells) or cells[month_index] not in _MONTHS:
            columns = {}
            continue
        month = _MONTHS.index(cells[month_index]) + 1
        numbers = [cells[columns[key]] if columns[key] < len(cells) else "" for key in _COLUMNS[1:]]
        if any(not _COUNT.fullmatch(number) for number in numbers):
            raise ValueError(f"Проверьте числа в строке «{_MONTHS[month - 1]}» помесячного плана.")
        expanded, news, rubrics, total = map(int, numbers)
        row = MonthlyPlanRow(
            month=month, expanded=expanded, news=news, rubrics=rubrics, total=total
        )
        if month in rows and rows[month] != row:
            raise ValueError(
                f"В помесячном плане разные значения для месяца «{_MONTHS[month - 1]}»."
            )
        rows[month] = row
    return [rows[month] for month in sorted(rows)]
