from __future__ import annotations
import time
import uuid
from datetime import datetime, timezone
from fastapi import UploadFile
from app.config import Settings
from app.models.schemas import VoicePipelineResponse, RabbitPublishResult, TtsResult, TranscriptResult, VadResult
from app.services.ai import AiService
from app.services.asr import AsrService
from app.services.preprocessing import AudioPreprocessor
from app.services.rabbitmq import RabbitMqPublisher
from app.services.storage import StorageService
from app.services.tts import TtsService
from app.services.vad import EnergyVad


class VoiceGateway:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.storage = StorageService(settings)
        self.preprocessor = AudioPreprocessor(settings)
        self.vad = EnergyVad(settings)
        self.asr = AsrService(settings)
        self.ai = AiService(settings)
        self.rabbit = RabbitMqPublisher(settings)
        self.tts = TtsService(settings, self.storage)

    async def process_message(
        self,
        audio: UploadFile,
        mode: str = 'detect_intent_only',
        user_id: str | None = None,
        session_id: str | None = None,
        mock_transcript: str | None = None,
        skip_tts: bool = False,
    ) -> VoicePipelineResponse:
        trace_id = f'trace_{uuid.uuid4().hex}'
        session_id = session_id or f'voice_sess_{uuid.uuid4().hex}'
        message_id = f'voice_msg_{uuid.uuid4().hex}'
        timings: dict[str, int] = {}
        errors: list[str] = []

        def tick() -> float:
            return time.perf_counter()

        def took(layer: str, start: float) -> None:
            timings[layer] = int((time.perf_counter() - start) * 1000)

        # 1. save input
        start = tick()
        input_path = await self.storage.save_upload(audio, message_id)
        took('save_upload', start)

        # 2. preprocess
        start = tick()
        processed_path = self.storage.processed_path(message_id)
        self.preprocessor.normalize(input_path, processed_path)
        took('preprocessing', start)

        # 3. VAD
        start = tick()
        vad_result = self.vad.analyze(processed_path)
        took('vad', start)

        if not vad_result.has_speech and not mock_transcript:
            rabbit = RabbitPublishResult(enabled=self.settings.rabbitmq_enabled, published=False)
            tts = TtsResult(enabled=self.settings.tts_enabled, generated=False)
            errors.append(vad_result.reason or 'no speech detected')
            return VoicePipelineResponse(
                trace_id=trace_id,
                session_id=session_id,
                message_id=message_id,
                mode=mode,  # type: ignore[arg-type]
                execution_enabled=self.settings.voice_ai_execution_enabled,
                vad=vad_result,
                transcript=None,
                ai=None,
                rabbitmq=rabbit,
                tts=tts,
                timings_ms=timings,
                errors=errors,
            )

        # 4. ASR
        start = tick()
        try:
            transcript = self.asr.transcribe(processed_path, mock_transcript=mock_transcript)
        except Exception as exc:
            took('asr', start)
            errors.append(str(exc))
            rabbit = RabbitPublishResult(enabled=self.settings.rabbitmq_enabled, published=False)
            tts = TtsResult(enabled=self.settings.tts_enabled, generated=False)
            return VoicePipelineResponse(
                trace_id=trace_id,
                session_id=session_id,
                message_id=message_id,
                mode=mode,  # type: ignore[arg-type]
                execution_enabled=self.settings.voice_ai_execution_enabled,
                vad=vad_result,
                transcript=None,
                ai=None,
                rabbitmq=rabbit,
                tts=tts,
                timings_ms=timings,
                errors=errors,
            )
        took('asr', start)

        # 5. AI
        start = tick()
        ai_result = self.ai.analyze(transcript.text, mode=mode, user_id=user_id, session_id=session_id)
        # Hard system guard.
        ai_result.execution_allowed = False
        ai_result.execution_status = 'not_executed'
        took('ai', start)

        # 6. RabbitMQ event
        event = {
            'event_id': f'evt_{uuid.uuid4().hex}',
            'event_type': 'voice.intent.detected' if ai_result.detected_intent.name != 'general_chat' else 'voice.message.processed',
            'source': 'voice-ai-service',
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'trace_id': trace_id,
            'session_id': session_id,
            'message_id': message_id,
            'user_id': user_id,
            'mode': mode,
            'transcript': transcript.model_dump(),
            'ai': ai_result.model_dump(),
            'audio_ref': str(input_path),
            'processed_audio_ref': str(processed_path),
            'execution_status': 'not_executed',
        }
        start = tick()
        # In this POC, RabbitMQ is an audit/event stream, not only an intent queue.
        # Always publish detect_intent_only messages so bad ASR/AI cases are visible and debuggable.
        should_publish = mode == 'detect_intent_only' or ai_result.should_publish_event
        rabbit = await self.rabbit.publish_voice_event(event) if should_publish else RabbitPublishResult(enabled=self.settings.rabbitmq_enabled, published=False)
        took('rabbitmq', start)

        # 7. TTS
        start = tick()
        tts = (
            TtsResult(enabled=self.settings.tts_enabled, generated=False, provider='skipped')
            if skip_tts
            else self.tts.synthesize(ai_result.reply_text, message_id)
        )
        took('tts', start)

        return VoicePipelineResponse(
            trace_id=trace_id,
            session_id=session_id,
            message_id=message_id,
            mode=mode,  # type: ignore[arg-type]
            execution_enabled=self.settings.voice_ai_execution_enabled,
            vad=vad_result,
            transcript=transcript,
            ai=ai_result,
            rabbitmq=rabbit,
            tts=tts,
            timings_ms=timings,
            errors=errors,
        )

    async def process_text_message(
        self,
        text: str,
        mode: str = 'chat_only',
        user_id: str | None = None,
        session_id: str | None = None,
        skip_tts: bool = False,
    ) -> VoicePipelineResponse:
        trace_id = f'trace_{uuid.uuid4().hex}'
        session_id = session_id or f'voice_sess_{uuid.uuid4().hex}'
        message_id = f'text_msg_{uuid.uuid4().hex}'
        timings: dict[str, int] = {}
        errors: list[str] = []

        def tick() -> float:
            return time.perf_counter()

        def took(layer: str, start: float) -> None:
            timings[layer] = int((time.perf_counter() - start) * 1000)

        clean_text = (text or '').strip()
        vad_result = VadResult(enabled=False, has_speech=True, reason='text input bypasses audio/VAD')
        if not clean_text:
            errors.append('Text message is empty.')
            return VoicePipelineResponse(
                trace_id=trace_id,
                session_id=session_id,
                message_id=message_id,
                mode=mode,  # type: ignore[arg-type]
                execution_enabled=self.settings.voice_ai_execution_enabled,
                vad=vad_result,
                transcript=None,
                ai=None,
                rabbitmq=RabbitPublishResult(enabled=self.settings.rabbitmq_enabled, published=False),
                tts=TtsResult(enabled=self.settings.tts_enabled, generated=False),
                timings_ms=timings,
                errors=errors,
            )

        transcript = TranscriptResult(
            text=clean_text,
            language='text',
            confidence=1.0,
            provider='text_input',
            model=None,
        )

        start = tick()
        ai_result = self.ai.analyze(transcript.text, mode=mode, user_id=user_id, session_id=session_id)
        ai_result.execution_allowed = False
        ai_result.execution_status = 'not_executed'
        took('ai', start)

        event_type = 'voice.intent.detected' if ai_result.detected_intent.name != 'general_chat' else 'voice.message.processed'
        event = {
            'event_id': f'evt_{uuid.uuid4().hex}',
            'event_type': event_type,
            'source': 'voice-ai-service',
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'trace_id': trace_id,
            'session_id': session_id,
            'message_id': message_id,
            'user_id': user_id,
            'mode': mode,
            'input_type': 'text',
            'transcript': transcript.model_dump(),
            'ai': ai_result.model_dump(),
            'execution_status': 'not_executed',
        }

        start = tick()
        # In this POC, RabbitMQ is an audit/event stream, not only an intent queue.
        # Always publish detect_intent_only messages so bad AI/intent cases are visible and debuggable.
        should_publish = mode == 'detect_intent_only' or ai_result.should_publish_event
        rabbit = await self.rabbit.publish_voice_event(event) if should_publish else RabbitPublishResult(enabled=self.settings.rabbitmq_enabled, published=False)
        took('rabbitmq', start)

        start = tick()
        tts = (
            TtsResult(enabled=self.settings.tts_enabled, generated=False, provider='skipped')
            if skip_tts
            else self.tts.synthesize(ai_result.reply_text, message_id)
        )
        took('tts', start)

        return VoicePipelineResponse(
            trace_id=trace_id,
            session_id=session_id,
            message_id=message_id,
            mode=mode,  # type: ignore[arg-type]
            execution_enabled=self.settings.voice_ai_execution_enabled,
            vad=vad_result,
            transcript=transcript,
            ai=ai_result,
            rabbitmq=rabbit,
            tts=tts,
            timings_ms=timings,
            errors=errors,
        )
