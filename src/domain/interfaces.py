from abc import ABC, abstractmethod
from pathlib import Path

from src.domain.assessment import AssessmentFinding, ReportMaterial
from src.domain.criteria import CriteriaExtraction, ProjectStatement
from src.domain.materials import (
    FrameObservation,
    MaterialComparison,
    MaterialSuggestion,
    SpeechFragment,
    Transcription,
)


class ICriteriaExtractor(ABC):
    @abstractmethod
    async def extract(self, text: str) -> CriteriaExtraction: ...


class IAssessmentAgent(ABC):
    @abstractmethod
    async def assess(
        self,
        goals: list[ProjectStatement],
        tasks: list[ProjectStatement],
        materials: list[ReportMaterial],
    ) -> list[AssessmentFinding]: ...


class IVideoTranscriber(ABC):
    @abstractmethod
    async def transcribe(self, video: Path) -> Transcription: ...


class IMaterialComparisonAgent(ABC):
    @abstractmethod
    async def compare(
        self,
        description: str,
        speech: list[SpeechFragment],
        frames: list[FrameObservation] | None = None,
    ) -> MaterialComparison: ...

    @abstractmethod
    async def suggest_alternative(
        self,
        candidates: list[ReportMaterial],
        speech: list[SpeechFragment],
        frames: list[FrameObservation],
    ) -> MaterialSuggestion | None: ...


class IMediaDescriptionAgent(ABC):
    @abstractmethod
    async def describe_frame(self, jpeg: bytes) -> str: ...

    @abstractmethod
    async def describe_video(
        self, frames: list[FrameObservation], speech: list[SpeechFragment]
    ) -> str: ...
