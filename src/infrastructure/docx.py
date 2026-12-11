from io import BytesIO
from xml.etree import ElementTree
from zipfile import BadZipFile, LargeZipFile, ZipFile
from zlib import error as ZlibError

_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MAX_DOCUMENT_XML = 4 * 1024 * 1024


def _paragraph_text(paragraph: ElementTree.Element) -> str:
    parts: list[str] = []
    for node in paragraph.iter():
        if node.tag == f"{_WORD}t":
            parts.append(node.text or "")
        elif node.tag in (f"{_WORD}br", f"{_WORD}cr"):
            parts.append("\n")
        elif node.tag == f"{_WORD}tab":
            parts.append("\t")
    return "".join(parts).strip()


def extract_docx_text(content: bytes) -> str:
    try:
        with ZipFile(BytesIO(content)) as archive:
            with archive.open("word/document.xml") as document:
                xml = document.read(_MAX_DOCUMENT_XML + 1)
        if len(xml) > _MAX_DOCUMENT_XML:
            raise ValueError("Текстовая часть файла .docx слишком велика.")
        if b"<!DOCTYPE" in xml.upper().replace(b"\x00", b""):
            raise ValueError("Файл .docx содержит неподдерживаемое объявление XML.")
        root = ElementTree.fromstring(xml)
    except (
        BadZipFile,
        LargeZipFile,
        ZlibError,
        KeyError,
        ElementTree.ParseError,
        RuntimeError,
        NotImplementedError,
    ) as exc:
        raise ValueError("Не удалось прочитать файл .docx.") from exc

    body = root.find(f"{_WORD}body")
    if body is None:
        raise ValueError("В файле .docx нет основного текста.")

    lines: list[str] = []
    for block in body:
        if block.tag == f"{_WORD}p":
            paragraph = _paragraph_text(block)
            if paragraph:
                lines.append(paragraph)
        elif block.tag == f"{_WORD}tbl":
            for row in block.findall(f"{_WORD}tr"):
                cells = [
                    " ".join(
                        part
                        for paragraph in cell.findall(f"{_WORD}p")
                        for part in _paragraph_text(paragraph).split()
                    )
                    for cell in row.findall(f"{_WORD}tc")
                ]
                if any(cells):
                    lines.append("\t".join(cells))
    return "\n".join(lines)
