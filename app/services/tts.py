from __future__ import annotations
from pathlib import Path
import shutil
import subprocess
from openai import OpenAI
from app.config import Settings
from app.models.schemas import TtsResult
from app.services.storage import StorageService


class TtsService:
    def __init__(self, settings: Settings, storage: StorageService):
        self.settings = settings
        self.storage = storage
        self.client = OpenAI(api_key=settings.openai_api_key) if settings.has_openai_key else None

    def synthesize(self, text: str, message_id: str) -> TtsResult:
        if not self.settings.tts_enabled:
            return TtsResult(enabled=False, generated=False)

        provider = self.settings.tts_provider.lower().strip()
        if provider == 'mock':
            return TtsResult(
                enabled=True,
                generated=False,
                provider='mock',
                model=None,
                error='TTS skipped: TTS_PROVIDER=mock',
            )

        if provider == 'piper':
            return self._synthesize_piper(text, message_id)

        if provider != 'openai':
            return TtsResult(
                enabled=True,
                generated=False,
                provider=provider,
                model=None,
                error=f'Unsupported TTS_PROVIDER={self.settings.tts_provider}',
            )

        if not self.client:
            return TtsResult(
                enabled=True,
                generated=False,
                provider='openai',
                model=self.settings.tts_model,
                error='TTS skipped: OPENAI_API_KEY is not configured',
            )

        return self._synthesize_openai(text, message_id)

    def _synthesize_openai(self, text: str, message_id: str) -> TtsResult:
        output_path = self.storage.tts_path(message_id)
        try:
            with self.client.audio.speech.with_streaming_response.create(
                model=self.settings.tts_model,
                voice=self.settings.tts_voice,
                input=text,
                response_format=self.settings.tts_response_format,
                instructions='Speak naturally and clearly. If the text is Arabic, use a friendly Egyptian Arabic tone.',
            ) as response:
                response.stream_to_file(output_path)

            return TtsResult(
                enabled=True,
                generated=True,
                audio_url=self.storage.public_audio_url(output_path),
                path=str(output_path),
                provider='openai',
                model=self.settings.tts_model,
            )
        except Exception as exc:
            return TtsResult(enabled=True, generated=False, provider='openai', model=self.settings.tts_model, error=str(exc))

    def _synthesize_piper(self, text: str, message_id: str) -> TtsResult:
        model_path = Path(self.settings.piper_model_path).expanduser() if self.settings.piper_model_path else None
        config_path = Path(self.settings.piper_config_path).expanduser() if self.settings.piper_config_path else None
        if not model_path or not model_path.is_file():
            return TtsResult(
                enabled=True,
                generated=False,
                provider='piper',
                model=str(model_path) if model_path else None,
                error='Piper model file is missing. Set PIPER_MODEL_PATH to an existing .onnx file.',
            )
        if config_path and not config_path.is_file():
            return TtsResult(
                enabled=True,
                generated=False,
                provider='piper',
                model=str(model_path),
                error='Piper config file is missing. Set PIPER_CONFIG_PATH to an existing .onnx.json file or leave it empty.',
            )

        output_path = self.storage.tts_path(message_id, extension='wav')
        output_path.parent.mkdir(parents=True, exist_ok=True)
        piper_bin = shutil.which(self.settings.piper_bin) or self.settings.piper_bin
        command = [
            piper_bin,
            '--model',
            str(model_path),
            '--output_file',
            str(output_path),
        ]
        if config_path:
            command.extend(['--config', str(config_path)])
        if self.settings.piper_speaker is not None:
            command.extend(['--speaker', str(self.settings.piper_speaker)])

        try:
            output_path.unlink(missing_ok=True)
            completed = subprocess.run(
                command,
                input=f'{text}\n',
                text=True,
                capture_output=True,
                timeout=self.settings.piper_timeout_seconds,
                check=False,
            )
            if completed.returncode != 0:
                error = (completed.stderr or completed.stdout or 'Piper failed').strip()
                return TtsResult(
                    enabled=True,
                    generated=False,
                    provider='piper',
                    model=str(model_path),
                    error=error[:1000],
                )
            if not output_path.is_file() or output_path.stat().st_size == 0:
                return TtsResult(
                    enabled=True,
                    generated=False,
                    provider='piper',
                    model=str(model_path),
                    error='Piper finished without creating audio output.',
                )

            return TtsResult(
                enabled=True,
                generated=True,
                audio_url=self.storage.public_audio_url(output_path),
                path=str(output_path),
                provider='piper',
                model=str(model_path),
            )
        except subprocess.TimeoutExpired:
            return TtsResult(
                enabled=True,
                generated=False,
                provider='piper',
                model=str(model_path),
                error=f'Piper timed out after {self.settings.piper_timeout_seconds} seconds',
            )
        except FileNotFoundError:
            return TtsResult(
                enabled=True,
                generated=False,
                provider='piper',
                model=str(model_path),
                error=f'Piper executable not found: {self.settings.piper_bin}',
            )
        except Exception as exc:
            return TtsResult(enabled=True, generated=False, provider='piper', model=str(model_path), error=str(exc))
