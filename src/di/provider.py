from dishka import Provider, Scope, provide

from src.core.config import Settings
from src.domain.interfaces import IVideoTranscriber
from src.domain.repositories import (
    BroadcastReviewRepository,
    MaterialCheckRepository,
    RequirementsRepository,
)
from src.domain.services.assessment import AssessmentService
from src.domain.services.criteria import CriteriaService
from src.infrastructure.sqlite import (
    SQLiteBroadcastReviewRepository,
    SQLiteDatabase,
    SQLiteMaterialCheckRepository,
    SQLiteRequirementsRepository,
)
from src.infrastructure.video_transcription import GigaAMTranscriber


class ServiceProvider(Provider):
    criteria_service = provide(CriteriaService, scope=Scope.REQUEST)
    assessment_service = provide(AssessmentService, scope=Scope.REQUEST)


class VideoProvider(Provider):
    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self._settings = settings

    @provide(scope=Scope.APP)
    def settings(self) -> Settings:
        return self._settings

    @provide(scope=Scope.APP)
    def video_transcriber(self, settings: Settings) -> IVideoTranscriber:
        return GigaAMTranscriber(settings)


class PersistenceProvider(Provider):
    def __init__(self, database: SQLiteDatabase) -> None:
        super().__init__()
        self._database = database

    @provide(scope=Scope.APP)
    def requirements(self) -> RequirementsRepository:
        return SQLiteRequirementsRepository(self._database)

    @provide(scope=Scope.APP)
    def broadcast_reviews(self) -> BroadcastReviewRepository:
        return SQLiteBroadcastReviewRepository(self._database)

    @provide(scope=Scope.APP)
    def material_checks(self) -> MaterialCheckRepository:
        return SQLiteMaterialCheckRepository(self._database)
