from typing import Annotated

from pydantic import BaseModel, StringConstraints

MAX_DOCUMENT_LENGTH = 24_000

DocumentText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_DOCUMENT_LENGTH)
]
RecordName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class ErrorResponse(BaseModel):
    detail: str
