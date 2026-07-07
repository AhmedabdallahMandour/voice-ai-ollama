# Voice AI POC Architecture - Local First with Ollama

This POC implements a **Voice AI Interaction Pipeline**, not a business command execution system.

Business execution is disabled by config and by hard guards in code:

```env
VOICE_AI_EXECUTION_ENABLED=false
```

## Flow

```mermaid
sequenceDiagram
    participant UI as Browser UI
    participant VG as Voice Gateway / FastAPI
    participant PRE as Audio Preprocessor / FFmpeg
    participant VAD as Energy VAD
    participant ASR as Local ASR / faster-whisper
    participant AI as Local AI / Ollama
    participant MQ as RabbitMQ
    participant TTS as TTS optional

    UI->>VG: POST /api/voice/message audio/webm
    VG->>PRE: Normalize to wav 16k mono
    PRE-->>VG: processed wav
    VG->>VAD: Detect speech
    VAD-->>VG: has_speech + RMS
    VG->>ASR: Transcribe locally
    ASR-->>VG: transcript
    VG->>AI: Analyze transcript, no execution
    AI-->>VG: reply_text + detected_intent
    VG->>MQ: Publish voice event
    VG->>TTS: Optional TTS
    VG-->>UI: transcript + AI result + RabbitMQ publish status + TTS status
```

## Layers

| Layer | Implementation in this POC | Notes |
|---|---|---|
| UI | `app/static` + MediaRecorder | Browser records `audio/webm` |
| Voice Gateway | FastAPI route + `VoiceGateway` | Orchestrates all layers |
| Preprocessing | FFmpeg wrapper | Converts to WAV, mono, 16kHz |
| VAD | Simple energy VAD | Replace later with Silero/WebRTC VAD |
| ASR | `faster-whisper` | Local speech-to-text; downloads model on first use |
| AI | Ollama `/api/chat` | Local small LLM with structured JSON schema |
| RabbitMQ | Topic exchange + queue | Stores events only, no business execution |
| TTS | Disabled/mock by default; Piper supported | UI falls back to browser speech when server audio is not generated |

## RabbitMQ Contract

Exchange:

```text
voice.events
```

Queue:

```text
voice.ai.events
```

Routing key:

```text
voice.intent.detected
```

Event shape:

```json
{
  "event_id": "evt_x",
  "event_type": "voice.intent.detected",
  "source": "voice-ai-service",
  "trace_id": "trace_x",
  "session_id": "voice_sess_x",
  "message_id": "voice_msg_x",
  "mode": "detect_intent_only",
  "transcript": {
    "text": "اعمل task لمراجعة invoice بكرة",
    "provider": "faster_whisper",
    "model": "base"
  },
  "ai": {
    "reply_text": "...",
    "provider": "ollama",
    "model": "qwen2.5:1.5b",
    "execution_allowed": false,
    "execution_status": "not_executed"
  },
  "execution_status": "not_executed"
}
```
