import re
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from src.domain.records import MaterialTable

_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_CONTENT = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_ESCAPE = re.compile(r"_(?=x[0-9a-fA-F]{4}_)")
_LABELS = {
    "match": "Соответствует описанию",
    "mismatch": "Не соответствует описанию",
    "insufficient": "Недостаточно данных",
}


def _column_name(column: int) -> str:
    name = ""
    while column:
        column, remainder = divmod(column - 1, 26)
        name = chr(65 + remainder) + name
    return name


def _sheet(tables: list[MaterialTable]) -> bytes:
    rows: list[tuple[bool, list[str], int]] = []
    for table in tables:
        if rows:
            rows.append((False, [], 1))
        rows.append((True, [*table.headers, "Результат проверки видео"], 1))
        for row in table.rows:
            cells = list(row.cells)
            if row.check is not None:
                result = row.check.comparison
                lines = [_LABELS[result.status], result.reason]
                if result.suggestion is not None:
                    lines.extend([
                        f"Возможно, видео относится к сюжету № {result.suggestion.number}.",
                        result.suggestion.reason,
                    ])
                cells.append("\n".join(lines))
            else:
                cells.append("")
            rows.append((False, cells, row.span))

    worksheet = ET.Element("worksheet", {"xmlns": _MAIN})
    widths: dict[int, int] = {}
    for _, cells, span in rows:
        for column, value in enumerate(cells, start=1):
            if span > 1 and column <= span:
                continue
            length = max((len(line) for line in value.splitlines()), default=0)
            widths[column] = max(widths.get(column, 8), min(length + 3, 64))
    if widths:
        columns = ET.SubElement(worksheet, "cols")
        for column, width in widths.items():
            ET.SubElement(columns, "col", {
                "min": str(column), "max": str(column), "width": str(width), "customWidth": "1",
            })
    sheet_data = ET.SubElement(worksheet, "sheetData")
    merges = []
    for number, (is_heading, cells, span) in enumerate(rows, start=1):
        row_element = ET.SubElement(sheet_data, "row", {"r": str(number)})
        if span > 1:
            merges.append(f"A{number}:{_column_name(span)}{number}")
        for column, value in enumerate(cells, start=1):
            if 1 < column <= span:
                continue
            cell = ET.SubElement(row_element, "c", {
                "r": f"{_column_name(column)}{number}",
                "t": "inlineStr",
                "s": "2" if is_heading else "1",
            })
            inline_string = ET.SubElement(cell, "is")
            text = ET.SubElement(inline_string, "t", {"xml:space": "preserve"})
            text.text = _ESCAPE.sub("_x005F_", _INVALID_XML.sub("", value)[:32_767])
    if merges:
        merge_cells = ET.SubElement(worksheet, "mergeCells", {"count": str(len(merges))})
        for reference in merges:
            ET.SubElement(merge_cells, "mergeCell", {"ref": reference})
    return ET.tostring(worksheet, encoding="utf-8", xml_declaration=True)


def material_workbook(tables: list[MaterialTable]) -> bytes:
    files = {
        "[Content_Types].xml": f"""
            <Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
              <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
              <Default Extension="xml" ContentType="application/xml"/>
              <Override PartName="/xl/workbook.xml" ContentType="{_CONTENT}.sheet.main+xml"/>
              <Override PartName="/xl/worksheets/sheet1.xml" ContentType="{_CONTENT}.worksheet+xml"/>
              <Override PartName="/xl/styles.xml" ContentType="{_CONTENT}.styles+xml"/>
            </Types>""",
        "_rels/.rels": f"""
            <Relationships xmlns="{_PACKAGE_REL}">
              <Relationship Id="rId1" Type="{_REL}/officeDocument" Target="xl/workbook.xml"/>
            </Relationships>""",
        "xl/workbook.xml": f"""
            <workbook xmlns="{_MAIN}" xmlns:r="{_REL}">
              <sheets><sheet name="Эфирная записка" sheetId="1" r:id="rId1"/></sheets>
            </workbook>""",
        "xl/_rels/workbook.xml.rels": f"""
            <Relationships xmlns="{_PACKAGE_REL}">
              <Relationship Id="rId1" Type="{_REL}/worksheet" Target="worksheets/sheet1.xml"/>
              <Relationship Id="rId2" Type="{_REL}/styles" Target="styles.xml"/>
            </Relationships>""",
        "xl/styles.xml": f"""
            <styleSheet xmlns="{_MAIN}">
              <fonts count="2">
                <font><sz val="11"/><name val="Calibri"/></font>
                <font><b/><sz val="11"/><name val="Calibri"/></font>
              </fonts>
              <fills count="2"><fill><patternFill patternType="none"/></fill>
                <fill><patternFill patternType="gray125"/></fill></fills>
              <borders count="1"><border/></borders>
              <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
              <cellXfs count="3">
                <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
                <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1">
                  <alignment vertical="top" wrapText="1"/>
                </xf>
                <xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"
                    applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
              </cellXfs>
              <cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
            </styleSheet>""",
    }
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for name, xml in files.items():
            archive.writestr(name, xml.strip())
        archive.writestr("xl/worksheets/sheet1.xml", _sheet(tables))
    return buffer.getvalue()
