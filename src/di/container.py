from dishka import AsyncContainer, make_async_container

from src.core.config import Settings
from src.di.provider import PersistenceProvider, ServiceProvider, VideoProvider
from src.infrastructure.sqlite import SQLiteDatabase
from src.infrastructure.yandex.provider import YandexProvider


def create_container(settings: Settings, database: SQLiteDatabase) -> AsyncContainer:
    return make_async_container(
        YandexProvider(settings),
        ServiceProvider(),
        PersistenceProvider(database),
        VideoProvider(settings),
    )
