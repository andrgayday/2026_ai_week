from collections.abc import AsyncIterator

import httpx
from dishka import Provider, Scope, provide

from src.core.config import Settings
from src.domain.interfaces import (
    IAssessmentAgent,
    ICriteriaExtractor,
    IMaterialComparisonAgent,
    IMediaDescriptionAgent,
)
from src.infrastructure.yandex.assessment import YandexAssessmentAgent
from src.infrastructure.yandex.client import YandexChatModel
from src.infrastructure.yandex.criteria import YandexCriteriaAgent
from src.infrastructure.yandex.materials import YandexMaterialComparisonAgent
from src.infrastructure.yandex.media_description import YandexMediaDescriptionAgent


class YandexProvider(Provider):
    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self._settings = settings

    @provide(scope=Scope.APP)
    async def client(self) -> AsyncIterator[YandexChatModel]:
        async with httpx.AsyncClient(
            base_url=self._settings.YANDEX_BASE_URL.unicode_string(),
            timeout=self._settings.YANDEX_TIMEOUT_SECONDS,
        ) as client:
            yield YandexChatModel(client, self._settings)

    @provide(scope=Scope.APP)
    def criteria_extractor(self, client: YandexChatModel) -> ICriteriaExtractor:
        return YandexCriteriaAgent(client)

    @provide(scope=Scope.APP)
    def assessment_agent(self, client: YandexChatModel) -> IAssessmentAgent:
        return YandexAssessmentAgent(client)

    @provide(scope=Scope.APP)
    def material_comparison_agent(self, client: YandexChatModel) -> IMaterialComparisonAgent:
        return YandexMaterialComparisonAgent(client)

    @provide(scope=Scope.APP)
    def media_description_agent(self, client: YandexChatModel) -> IMediaDescriptionAgent:
        return YandexMediaDescriptionAgent(client)
