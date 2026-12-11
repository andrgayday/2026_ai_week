from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from src.domain.assessment import AssessmentStatus
from src.domain.criteria import CriterionText


class SpeechFragment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    end: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    text: CriterionText

    @model_validator(mode="after")
    def validate_interval(self) -> Self:
        if self.end < self.start:
            raise ValueError("Конец фрагмента предшествует началу.")
        return self


class TranscriptSegment(SpeechFragment):
    words: list[SpeechFragment]


class Transcription(BaseModel):
    segments: list[TranscriptSegment]


class MediaDescription(BaseModel):
    text: CriterionText


class FrameObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    time: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class SourceComparison(BaseModel):
    status: AssessmentStatus
    reason: CriterionText


class MaterialSuggestion(BaseModel):
    material_id: str
    number: str
    reason: CriterionText


class MaterialComparison(SourceComparison):
    evidence: list[SpeechFragment]
    visual_evidence: list[FrameObservation] | None = None
    visual_check: SourceComparison | None = None
    speech_check: SourceComparison | None = None
    suggestion: MaterialSuggestion | None = None
