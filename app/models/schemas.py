from __future__ import annotations
from typing import Literal
from pydantic import BaseModel, Field


VoiceMode = Literal['chat_only', 'detect_intent_only']
ExecutionStatus = Literal['not_executed']
RiskLevel = Literal['none', 'low', 'medium', 'high']


class TranscriptResult(BaseModel):
    text: str
    language: str | None = None
    confidence: float | None = None
    provider: str
    model: str | None = None


class VadResult(BaseModel):
    enabled: bool
    has_speech: bool
    rms: float | None = None
    speech_duration_ms: int | None = None
    reason: str | None = None


class IntentEntities(BaseModel):
    title: str | None = None
    assignee: str | None = None
    date: str | None = None
    time: str | None = None
    object_type: str | None = None
    object_id: str | None = None
    raw_target: str | None = None


class DetectedIntent(BaseModel):
    name: str = Field(default='general_chat')
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    entities: IntentEntities = Field(default_factory=IntentEntities)
    requires_confirmation: bool = False
    risk_level: RiskLevel = 'none'


class AiResult(BaseModel):
    reply_text: str
    detected_intent: DetectedIntent = Field(default_factory=DetectedIntent)
    should_publish_event: bool = True
    execution_allowed: bool = False
    execution_status: ExecutionStatus = 'not_executed'
    provider: str
    model: str | None = None


class RabbitPublishResult(BaseModel):
    enabled: bool
    published: bool
    exchange: str | None = None
    queue: str | None = None
    routing_key: str | None = None
    error: str | None = None


class TtsResult(BaseModel):
    enabled: bool
    generated: bool
    audio_url: str | None = None
    path: str | None = None
    provider: str | None = None
    model: str | None = None
    error: str | None = None


class VoicePipelineResponse(BaseModel):
    trace_id: str
    session_id: str
    message_id: str
    mode: VoiceMode
    execution_enabled: bool
    vad: VadResult
    transcript: TranscriptResult | None = None
    ai: AiResult | None = None
    rabbitmq: RabbitPublishResult
    tts: TtsResult
    timings_ms: dict[str, int]
    errors: list[str] = Field(default_factory=list)
