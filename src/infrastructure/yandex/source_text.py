import re

_SENTENCES = re.compile(r"\S[^\r\n]*?(?:[.!?;](?=\s|$)|(?=[\r\n]|$))")


class NumberedSource:
    def __init__(self, text: str) -> None:
        self._text = text
        self._fragments = list(_SENTENCES.finditer(text))

    def annotated(self) -> str:
        return "\n".join(
            f"[{position}] {fragment.group()}"
            for position, fragment in enumerate(self._fragments, 1)
        )

    def quote(self, start: int, end: int) -> str:
        if not 1 <= start <= end <= len(self._fragments):
            return ""
        first = self._fragments[start - 1].start()
        last = self._fragments[end - 1].end()
        return self._text[first:last].strip()
