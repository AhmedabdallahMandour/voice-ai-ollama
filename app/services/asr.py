from __future__ import annotations
from functools import lru_cache
from pathlib import Path
from openai import OpenAI
from app.config import Settings
from app.models.schemas import TranscriptResult


@lru_cache(maxsize=4)
def load_faster_whisper_model(model_name: str, device: str, compute_type: str):
    try:
        from faster_whisper import WhisperModel
    except Exception as exc:
        raise RuntimeError(
            'faster-whisper is not installed. Run: pip install faster-whisper '
            'or rebuild Docker image.'
        ) from exc

    return WhisperModel(
        model_name,
        device=device,
        compute_type=compute_type,
    )


class AsrService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = OpenAI(api_key=settings.openai_api_key) if settings.has_openai_key else None

    def transcribe(self, audio_path: Path, mock_transcript: str | None = None) -> TranscriptResult:
        provider = self.settings.asr_provider.strip().lower()

        if mock_transcript:
            return TranscriptResult(
                text=mock_transcript,
                language='manual_override',
                confidence=1.0,
                provider='mock_transcript',
                model=None,
            )

        if provider == 'faster_whisper':
            return self._transcribe_faster_whisper(audio_path)

        if provider == 'mock':
            raise ValueError(
                'ASR_PROVIDER=mock and no mock_transcript was provided. '
                'For real local voice, set ASR_PROVIDER=faster_whisper.'
            )

        if provider == 'openai':
            if not self.client:
                raise ValueError('ASR_PROVIDER=openai but OPENAI_API_KEY is missing.')
            return self._transcribe_openai(audio_path)

        raise ValueError(f'Unsupported ASR_PROVIDER={self.settings.asr_provider}')

    def _load_faster_whisper(self):
        return load_faster_whisper_model(
            self.settings.faster_whisper_model,
            self.settings.faster_whisper_device,
            self.settings.faster_whisper_compute_type,
        )

    def _transcribe_faster_whisper(self, audio_path: Path) -> TranscriptResult:
        model = self._load_faster_whisper()
        language = (self.settings.faster_whisper_language or '').strip() or None
        segments, info = model.transcribe(
            str(audio_path),
            language=language,
            task='transcribe',
            vad_filter=False,
            beam_size=self.settings.faster_whisper_beam_size,
            best_of=1,
            temperature=0.0,
            condition_on_previous_text=False,
            initial_prompt=(
                'المستخدم يتكلم غالبًا مصري عربي مع كلمات English business مثل task, invoice, customer, file, workflow, notification. '
                'اكتب الكلام كما قيل بدون ترجمة.'
            ),
        )
        text_parts = []
        for segment in segments:
            if segment.text:
                text_parts.append(segment.text.strip())
        text = ' '.join(text_parts).strip()
        if not text:
            raise ValueError('faster-whisper did not detect any transcript from the audio.')

        return TranscriptResult(
            text=text,
            language=getattr(info, 'language', None),
            confidence=getattr(info, 'language_probability', None),
            provider='faster_whisper',
            model=self.settings.faster_whisper_model,
        )

    def _transcribe_openai(self, audio_path: Path) -> TranscriptResult:
        with audio_path.open('rb') as audio_file:
            transcription = self.client.audio.transcriptions.create(
                model=self.settings.asr_model,
                file=audio_file,
                response_format='json',
                prompt='The user may speak Egyptian Arabic mixed with English ERP terms: task, invoice, customer, file, workflow, notification, calendar.',
            )

        return TranscriptResult(
            text=getattr(transcription, 'text', str(transcription)),
            language=getattr(transcription, 'language', None),
            confidence=None,
            provider='openai',
            model=self.settings.asr_model,
        )
