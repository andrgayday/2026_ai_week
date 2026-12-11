import asyncio
import logging
import sys
from pathlib import Path

from pydantic import ValidationError

from src.core.config import Settings
from src.domain.exceptions import (
    MediaDecodeError,
    ModelTimeout,
    ModelUnavailable,
    ModelUpstreamError,
)
from src.domain.interfaces import IVideoTranscriber
from src.domain.materials import Transcription

logger = logging.getLogger(__name__)
_WORKER = Path(__file__).with_name("gigaam_worker.py")


async def _run(*command: str) -> int:
    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        return await process.wait()
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()


class GigaAMTranscriber(IVideoTranscriber):
    def __init__(self, settings: Settings) -> None:
        existing = Path.home() / "Downloads" / "Конкурс " / ".venv" / "bin" / "python"
        self._python = settings.GIGAAM_PYTHON or (
            existing if existing.is_file() else Path(sys.executable)
        )
        self._cache = settings.GIGAAM_CACHE_DIR.expanduser().absolute()
        self._timeout = settings.MATERIAL_TRANSCRIPTION_TIMEOUT_SECONDS
        self._slot = asyncio.Lock()

    async def transcribe(self, video: Path) -> Transcription:
        wav = video.with_name("speech.wav")
        output = video.with_name("transcript.json")
        try:
            async with asyncio.timeout(self._timeout), self._slot:
                await self._decode(video, wav)
                await self._recognize(wav, output)
            return Transcription.model_validate_json(output.read_bytes())
        except TimeoutError as exc:
            raise ModelTimeout("Не удалось распознать видео за отведённое время.") from exc
        except (OSError, ValidationError) as exc:
            raise ModelUpstreamError(
                "Не удалось прочитать результат распознавания GigaAM."
            ) from exc

    async def _decode(self, video: Path, wav: Path) -> None:
        try:
            code = await _run(
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-y",
                "-protocol_whitelist",
                "file",
                "-format_whitelist",
                "mov,matroska,webm,avi,mpegts,mpeg,flv,ogg,asf",
                "-i",
                str(video),
                "-map",
                "0:a:0",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                str(wav),
            )
        except FileNotFoundError as exc:
            raise ModelUnavailable("Для чтения видео нужен ffmpeg в PATH.") from exc
        if code:
            raise MediaDecodeError("Не удалось прочитать видео или в нём нет звуковой дорожки.")

    async def _recognize(self, wav: Path, output: Path) -> None:
        try:
            code = await _run(
                str(self._python.expanduser()),
                "-B",
                str(_WORKER),
                str(wav),
                str(self._cache),
                str(output),
            )
        except OSError as exc:
            raise ModelUnavailable(
                "Проверьте путь GIGAAM_PYTHON к Python с установленной GigaAM."
            ) from exc
        if code == 3:
            raise ModelUnavailable("Укажите в GIGAAM_PYTHON путь к Python с установленной GigaAM.")
        if code == 4:
            raise ModelUnavailable(
                "Не найдены локальные файлы GigaAM-v4 RNNT и VAD. Проверьте GIGAAM_CACHE_DIR."
            )
        if code:
            logger.warning("GigaAM завершила распознавание с кодом %d.", code)
            raise ModelUpstreamError("GigaAM не смогла распознать звук. Попробуйте другой файл.")
