from __future__ import annotations
from pathlib import Path
from fastapi import UploadFile
from app.config import Settings


class StorageService:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def save_upload(self, file: UploadFile, message_id: str) -> Path:
        suffix = Path(file.filename or 'audio.webm').suffix or '.webm'
        safe_suffix = suffix.lower()[:10]
        output_path = self.settings.storage_dir / 'input' / f'{message_id}{safe_suffix}'
        data = await file.read()
        if len(data) > self.settings.max_audio_bytes:
            raise ValueError(f'audio file too large: {len(data)} bytes')
        output_path.write_bytes(data)
        return output_path

    def processed_path(self, message_id: str) -> Path:
        return self.settings.storage_dir / 'processed' / f'{message_id}.wav'

    def tts_path(self, message_id: str, extension: str | None = None) -> Path:
        ext = (extension or self.settings.tts_response_format).lower().strip('.') or 'mp3'
        return self.settings.storage_dir / 'output' / f'{message_id}.{ext}'

    def public_audio_url(self, path: Path) -> str:
        # FastAPI mounts /storage to the local storage directory.
        relative = path.relative_to(self.settings.storage_dir).as_posix()
        return f'/storage/{relative}'
