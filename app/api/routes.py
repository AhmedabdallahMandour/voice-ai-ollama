from __future__ import annotations
from fastapi import APIRouter, Depends, File, Form, UploadFile
from app.config import Settings, get_settings
from app.models.schemas import VoicePipelineResponse
from app.services.gateway import VoiceGateway
from app.services.rabbitmq import RabbitMqPublisher

router = APIRouter(prefix='/api')


def get_gateway(settings: Settings = Depends(get_settings)) -> VoiceGateway:
    return VoiceGateway(settings)


@router.get('/health')
def health(settings: Settings = Depends(get_settings)) -> dict:
    return {
        'status': 'ok',
        'app': settings.app_name,
        'execution_enabled': settings.voice_ai_execution_enabled,
        'asr_provider': settings.asr_provider,
        'ai_provider': settings.ai_provider,
        'tts_enabled': settings.tts_enabled,
        'tts_provider': settings.tts_provider,
        'rabbitmq_enabled': settings.rabbitmq_enabled,
        'has_openai_key': settings.has_openai_key,
        'faster_whisper_model': settings.faster_whisper_model,
        'faster_whisper_beam_size': settings.faster_whisper_beam_size,
        'ollama_base_url': settings.ollama_base_url,
        'ollama_model': settings.ollama_model,
        'ollama_num_predict': settings.ollama_num_predict,
        'ollama_chat_num_predict': settings.ollama_chat_num_predict,
        'ollama_keep_alive': settings.ollama_keep_alive,
        'piper_model_path': settings.piper_model_path,
    }


@router.get('/debug/rabbitmq')
async def debug_rabbitmq(settings: Settings = Depends(get_settings)) -> dict:
    return await RabbitMqPublisher(settings).check_connection()


@router.post('/voice/message', response_model=VoicePipelineResponse)
async def voice_message(
    audio: UploadFile = File(...),
    mode: str = Form('detect_intent_only'),
    user_id: str | None = Form(None),
    session_id: str | None = Form(None),
    mock_transcript: str | None = Form(None),
    skip_tts: bool = Form(False),
    gateway: VoiceGateway = Depends(get_gateway),
) -> VoicePipelineResponse:
    return await gateway.process_message(
        audio=audio,
        mode=mode,
        user_id=user_id,
        session_id=session_id,
        mock_transcript=mock_transcript,
        skip_tts=skip_tts,
    )


@router.post('/chat/message', response_model=VoicePipelineResponse)
async def chat_message(
    text: str = Form(...),
    mode: str = Form('chat_only'),
    user_id: str | None = Form(None),
    session_id: str | None = Form(None),
    skip_tts: bool = Form(False),
    gateway: VoiceGateway = Depends(get_gateway),
) -> VoicePipelineResponse:
    return await gateway.process_text_message(
        text=text,
        mode=mode,
        user_id=user_id,
        session_id=session_id,
        skip_tts=skip_tts,
    )
