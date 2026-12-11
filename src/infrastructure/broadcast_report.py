import re
from collections import defaultdict, deque
from dataclasses import dataclass

from src.domain.assessment import ReportMaterial
from src.domain.duration import parse_duration_seconds
from src.domain.records import MaterialCheckRecord, MaterialTable, MaterialTableRow

_DATE = re.compile(r"\b\d{1,2}[./]\d{1,2}[./]\d{4}\b|\b\d{4}-\d{2}-\d{2}\b")
_DATE_LINE = re.compile(rf"^[ \t]*({_DATE.pattern})", re.MULTILINE)
_DURATION = re.compile(r"(?:\d{1,3}:)?\d{1,3}[:.,]\d{1,2}")
_ROW_NUMBER = re.compile(r"^[ \t]*(\d+)[ \t]*[.)]?[ \t]*\r?$", re.MULTILINE)
_SUMMARY = re.compile(r"^\s*(?:итого|всего|общее количество)\b", re.IGNORECASE | re.MULTILINE)


@dataclass(frozen=True)
class _Columns:
    descriptions: tuple[int, ...]
    number: int | None
    date: int | None
    duration: int | None


def _columns(cells: list[str]) -> _Columns | None:
    normalized = [re.sub(r"[^\w№]+", " ", cell.lower()).strip() for cell in cells]
    descriptions = tuple(
        i
        for i, cell in enumerate(normalized)
        if cell.startswith(
            (
                "тема",
                "название",
                "наименование",
                "краткое ",
                "описание",
                "содержание",
                "аннотация",
                "вид материала",
                "тип материала",
                "формат",
            )
        )
    )
    date = next((i for i, cell in enumerate(normalized) if cell.startswith("дата")), None)
    duration = next(
        (
            i
            for i, cell in enumerate(normalized)
            if cell.startswith(("хронометраж", "длительность"))
        ),
        None,
    )
    number = next((i for i, cell in enumerate(normalized) if cell.startswith(("№", "номер"))), None)
    if not descriptions or (date is None and duration is None and number is None):
        return None
    return _Columns(descriptions, number, date, duration)


def _material(
    ordinal: int, number: str, description: str, dates: str, duration: str, evidence: str
) -> ReportMaterial:
    first_airing = re.split(r"\bповтор\b", dates, maxsplit=1, flags=re.IGNORECASE)[0]
    date = _DATE.search(first_airing)
    seconds = parse_duration_seconds(duration)
    return ReportMaterial(
        id=f"M{ordinal:03d}",
        number=number or str(ordinal),
        description=description,
        broadcast_date=date.group() if date else "",
        duration=f"{seconds // 60}:{seconds % 60:02d}" if seconds is not None else duration,
        duration_seconds=seconds,
        evidence=evidence,
    )


def _cell(cells: list[str], index: int | None) -> str:
    return cells[index] if index is not None and index < len(cells) else ""


@dataclass
class _SourceTable:
    headers: list[str]
    columns: _Columns
    rows: list[tuple[str, list[str]]]


def _source_tables(text: str) -> list[_SourceTable]:
    tables: list[_SourceTable] = []
    current: _SourceTable | None = None
    for line in text.splitlines():
        if "\t" in line:
            cells = [cell.strip() for cell in line.split("\t")]
        elif "|" in line:
            row = line.strip().removeprefix("|").removesuffix("|")
            cells = [cell.strip().replace(r"\|", "|") for cell in re.split(r"(?<!\\)\|", row)]
        else:
            if line.strip():
                if current is not None and _SUMMARY.match(line):
                    current.rows.append((line, [line.strip()]))
                current = None
            continue
        columns = _columns(cells)
        if columns is not None:
            current = _SourceTable(cells, columns, [])
            tables.append(current)
            continue
        if current is None or all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells):
            continue
        current.rows.append((line, cells))
        if _SUMMARY.match(" ".join(cells)):
            current = None
    return tables


def _tabular_materials(text: str) -> list[ReportMaterial]:
    materials: list[ReportMaterial] = []
    for table in _source_tables(text):
        columns = table.columns
        for line, cells in table.rows:
            if _SUMMARY.match(" ".join(cells)):
                continue
            number = _cell(cells, columns.number)
            description = " ".join(
                cell for index in columns.descriptions if (cell := _cell(cells, index))
            )
            dates = _cell(cells, columns.date)
            duration = _cell(cells, columns.duration)
            if description or dates or duration or number:
                materials.append(
                    _material(len(materials) + 1, number, description, dates, duration, line)
                )
    return materials


def _flattened_materials(text: str) -> list[ReportMaterial]:
    header = re.search(r"^\s*(?:Хронометраж|Длительность)\s*$", text, re.IGNORECASE | re.MULTILINE)
    if header is None:
        return []
    body = _SUMMARY.split(text[header.end() :], maxsplit=1)[0]
    numbers = list(_ROW_NUMBER.finditer(body))
    materials: list[ReportMaterial] = []
    for index, number in enumerate(numbers):
        end = numbers[index + 1].start() if index + 1 < len(numbers) else len(body)
        entry = body[number.end() : end]
        date = _DATE_LINE.search(entry)
        lines = [line.strip() for line in entry.splitlines() if line.strip()]
        duration = lines[-1] if lines and _DURATION.fullmatch(lines[-1]) else ""
        if date is None and not duration:
            continue
        description = entry[: date.start()] if date else "\n".join(lines[:-1])
        materials.append(
            _material(
                len(materials) + 1,
                number[1],
                " ".join(description.split()),
                date[1] if date else "",
                duration,
                body[number.start() : end].strip(),
            )
        )
    return materials


def read_broadcast_materials(text: str) -> list[ReportMaterial]:
    return _tabular_materials(text) or _flattened_materials(text)


def material_review_tables(
    text: str, materials: list[ReportMaterial], checks: list[MaterialCheckRecord]
) -> list[MaterialTable]:
    by_line: dict[str, deque[ReportMaterial]] = defaultdict(deque)
    for material in materials:
        by_line[material.evidence.strip()].append(material)
    by_material = {check.material_id: check for check in checks}
    matched: set[str] = set()
    tables = []
    for table in _source_tables(text):
        if not table.rows:
            continue
        width = max(len(table.headers), max(len(cells) for _, cells in table.rows))
        rows = []
        for line, cells in table.rows:
            candidates = by_line[line.strip()]
            material = candidates.popleft() if candidates else None
            if material is not None:
                matched.add(material.id)
            rows.append(MaterialTableRow(
                cells=[*cells, *([""] * (width - len(cells)))],
                span=width if len(cells) == 1 and _SUMMARY.match(cells[0]) else 1,
                material=material,
                check=by_material.get(material.id) if material is not None else None,
            ))
        headers = [*table.headers, *([""] * (width - len(table.headers)))]
        tables.append(MaterialTable(headers=headers, rows=rows))

    unmatched = [material for material in materials if material.id not in matched]
    if unmatched:
        tables.append(MaterialTable(
            headers=["№", "Тема сюжета", "Дата выхода сюжета", "Хронометраж"],
            rows=[
                MaterialTableRow(
                    cells=[
                        material.number, material.description, material.broadcast_date, material.duration
                    ],
                    material=material,
                    check=by_material.get(material.id),
                )
                for material in unmatched
            ],
        ))
    return tables
