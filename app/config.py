from functools import lru_cache
from pathlib import Path
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8', extra='ignore')

    app_name: str = 'voice-ai-poc-ollama'
    app_host: str = '0.0.0.0'
    app_port: int = 8000
    environment: str = 'local'
    log_level: str = 'INFO'

    voice_ai_execution_enabled: bool = False

    # Providers
    asr_provider: str = 'faster_whisper'
    ai_provider: str = 'ollama'
    tts_provider: str = 'mock'

    # Local ASR
    faster_whisper_model: str = 'base'
    faster_whisper_device: str = 'cpu'
    faster_whisper_compute_type: str = 'int8'
    faster_whisper_language: str | None = None
    faster_whisper_beam_size: int = 1

    # Local AI
    ollama_base_url: str = 'http://ollama:11434'
    ollama_model: str = 'qwen2.5:1.5b'
    ollama_timeout_seconds: float = 120.0
    ollama_num_predict: int = 220
    ollama_chat_num_predict: int = 90
    ollama_keep_alive: str = '10m'

    # Optional OpenAI fallback only
    openai_api_key: str | None = None
    asr_model: str = 'gpt-4o-mini-transcribe'
    ai_model: str = 'gpt-4o-mini'
    tts_model: str = 'gpt-4o-mini-tts'
    tts_voice: str = 'coral'
    piper_bin: str = 'piper'
    piper_model_path: str | None = None
    piper_config_path: str | None = None
    piper_speaker: int | None = None
    piper_timeout_seconds: float = 60.0

    storage_dir: Path = Path('storage')
    max_audio_mb: int = 25
    preprocess_target_sample_rate: int = 16000
    preprocess_target_channels: int = 1

    vad_enabled: bool = True
    vad_min_rms: int = 250
    vad_min_speech_ms: int = 250

    rabbitmq_enabled: bool = True
    rabbitmq_url: str = 'amqp://guest:guest@localhost:5672/'
    rabbitmq_connect_timeout_seconds: float = 3.0
    voice_events_exchange: str = 'voice.events'
    voice_events_queue: str = 'voice.ai.events'
    voice_events_routing_key: str = 'voice.intent.detected'

    tts_enabled: bool = False
    tts_response_format: str = 'mp3'

    @field_validator('piper_model_path', 'piper_config_path', 'piper_speaker', mode='before')
    @classmethod
    def empty_piper_value_to_none(cls, value: object) -> object:
        if value == '':
            return None
        return value

    @property
    def max_audio_bytes(self) -> int:
        return self.max_audio_mb * 1024 * 1024

    @property
    def has_openai_key(self) -> bool:
        return bool(self.openai_api_key and self.openai_api_key.strip())


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    (settings.storage_dir / 'input').mkdir(parents=True, exist_ok=True)
    (settings.storage_dir / 'processed').mkdir(parents=True, exist_ok=True)
    (settings.storage_dir / 'output').mkdir(parents=True, exist_ok=True)
    (settings.storage_dir / 'piper').mkdir(parents=True, exist_ok=True)
    return settings
