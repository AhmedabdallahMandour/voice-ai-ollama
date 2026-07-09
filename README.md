# Voice AI Service

Local-first Voice AI proof of concept for an Egyptian Arabic / English ERP assistant.
The service accepts browser text or microphone audio, turns speech into text, asks a local LLM for a reply or intent classification, publishes audit events to RabbitMQ, and optionally generates server-side speech.

> This project detects intent. It does not execute business actions.

## Table of Contents

- [Overview](#overview)
- [Architecture](#architecture)
- [Request Flows](#request-flows)
- [Quick Start](#quick-start)
- [Configuration](#configuration)
- [API Reference](#api-reference)
- [RabbitMQ Event Contract](#rabbitmq-event-contract)
- [Storage Layout](#storage-layout)
- [Operations](#operations)
- [TTS Options](#tts-options)
- [Performance Guide](#performance-guide)
- [Troubleshooting](#troubleshooting)
- [Project Structure](#project-structure)
- [Development Checks](#development-checks)

## Overview

The default runtime is fully local:

| Layer | Default implementation | Purpose |
| --- | --- | --- |
| Browser UI | `app/static` | Records audio, sends text/audio requests, plays replies. |
| API gateway | FastAPI | Serves the UI and exposes voice/chat endpoints. |
| Audio preprocessing | FFmpeg | Converts uploads to mono 16 kHz WAV. |
| Voice activity detection | Energy-based VAD | Rejects silent or empty recordings early. |
| Speech-to-text | `faster-whisper` | Transcribes local audio without cloud dependency. |
| AI / intent detection | Ollama | Produces replies and structured intent output. |
| Event stream | RabbitMQ | Stores audit/debug events for downstream consumers. |
| Text-to-speech | Browser speech by default; Piper optional | Plays assistant replies quickly or generates files. |

OpenAI providers are optional and only used when configured with `OPENAI_API_KEY`.

## Safety Contract

Business execution is intentionally disabled by configuration and by code-level guards:

```env
VOICE_AI_EXECUTION_ENABLED=false
```

Every pipeline response is forced to return:

```json
{
  "execution_allowed": false,
  "execution_status": "not_executed"
}
```

That means the service can detect requests such as "create a task" or "search a file", publish an event, and return a response. It never creates tasks, edits invoices, inserts calendar events, modifies files, or calls downstream business APIs.

## Architecture

```mermaid
flowchart LR
    User["User"] --> UI["Browser UI<br/>MediaRecorder + speechSynthesis"]
    UI --> API["FastAPI<br/>app.main + routes"]
    API --> Gateway["VoiceGateway<br/>pipeline orchestrator"]

    Gateway --> Storage["StorageService<br/>input / processed / output"]
    Gateway --> Preprocess["FFmpeg<br/>audio normalization"]
    Gateway --> VAD["Energy VAD<br/>speech gate"]
    Gateway --> ASR["ASR<br/>faster-whisper"]
    Gateway --> AI["AI Service<br/>Ollama by default"]
    Gateway --> MQ["RabbitMQ<br/>voice.events"]
    Gateway --> TTS["TTS<br/>browser / Piper / OpenAI"]

    AI -.-> OpenAI["OpenAI providers<br/>optional fallback"]
    TTS -.-> Output["/storage/output<br/>optional file output"]
    MQ --> Consumers["Future consumers<br/>audit, workflows, analytics"]
```

### Runtime Containers

```mermaid
flowchart TB
    subgraph Host["Local machine"]
        Browser["Browser<br/>http://localhost:8000"]
        StorageMount["./storage<br/>persistent audio files"]
    end

    subgraph Compose["Docker Compose"]
        Service["voice-ai-service<br/>FastAPI + FFmpeg + faster-whisper"]
        Ollama["ollama<br/>local LLM runtime"]
        Rabbit["rabbitmq:3.13-management<br/>AMQP + management UI"]
        HfCache["hf_cache volume<br/>Whisper model cache"]
        OllamaData["ollama_data volume<br/>LLM model cache"]
    end

    Browser <--> Service
    Service <--> Ollama
    Service <--> Rabbit
    Service --> StorageMount
    Service --> HfCache
    Ollama --> OllamaData
```

## Request Flows

### Voice Message

```mermaid
sequenceDiagram
    autonumber
    participant UI as Browser UI
    participant API as FastAPI Route
    participant GW as VoiceGateway
    participant FF as FFmpeg
    participant VAD as Energy VAD
    participant ASR as faster-whisper
    participant AI as Ollama / AI Service
    participant MQ as RabbitMQ
    participant TTS as TTS Service

    UI->>API: POST /api/voice/message (audio/webm)
    API->>GW: process_message(audio, mode, user_id, session_id)
    GW->>GW: create trace_id, session_id, message_id
    GW->>GW: save raw upload to storage/input
    GW->>FF: normalize to WAV, mono, 16 kHz
    FF-->>GW: processed WAV in storage/processed
    GW->>VAD: analyze processed audio
    VAD-->>GW: has_speech, RMS, speech duration

    alt no speech and no mock transcript
        GW-->>API: response with VAD error
        API-->>UI: transcript=null, ai=null, errors[]
    else speech accepted
        GW->>ASR: transcribe processed audio
        ASR-->>GW: transcript
        GW->>AI: reply or intent detection
        AI-->>GW: reply_text, detected_intent, publish flag
        GW->>GW: force execution_allowed=false

        opt detect_intent_only or AI publish flag
            GW->>MQ: publish voice event
            MQ-->>GW: publish status
        end

        opt backend TTS enabled and skip_tts=false
            GW->>TTS: synthesize reply_text
            TTS-->>GW: audio_url or error
        end

        GW-->>API: VoicePipelineResponse
        API-->>UI: transcript, AI result, RabbitMQ status, TTS status, timings
    end
```

### Text Message

```mermaid
sequenceDiagram
    autonumber
    participant UI as Browser UI
    participant API as FastAPI Route
    participant GW as VoiceGateway
    participant AI as Ollama / AI Service
    participant MQ as RabbitMQ
    participant TTS as TTS Service

    UI->>API: POST /api/chat/message (text)
    API->>GW: process_text_message(text, mode, user_id, session_id)
    GW->>GW: bypass audio, preprocessing, VAD, and ASR
    GW->>AI: analyze text transcript
    AI-->>GW: reply_text and detected_intent
    GW->>GW: force execution_allowed=false

    opt detect_intent_only or AI publish flag
        GW->>MQ: publish text event
        MQ-->>GW: publish status
    end

    opt backend TTS enabled and skip_tts=false
        GW->>TTS: synthesize reply_text
        TTS-->>GW: audio_url or error
    end

    GW-->>API: VoicePipelineResponse
    API-->>UI: response JSON
```

### Mode Decision

```mermaid
flowchart TD
    Start([Incoming message]) --> Input{Input type}
    Input -->|Text| TextTranscript["Use text as transcript"]
    Input -->|Voice| Save["Save upload"]
    Save --> Normalize["Normalize audio with FFmpeg"]
    Normalize --> SpeechGate{VAD has speech?}
    SpeechGate -->|No, no mock transcript| Stop["Return no-speech response"]
    SpeechGate -->|Yes or mock transcript| Transcribe["Transcribe with faster-whisper"]
    Transcribe --> Analyze
    TextTranscript --> Analyze["AI analysis"]

    Analyze --> Mode{Mode}
    Mode -->|chat_only| FastReply["Short chat reply<br/>usually no RabbitMQ event"]
    Mode -->|detect_intent_only| Intent["Structured intent result<br/>always publish audit event"]
    FastReply --> Guard["Apply no-execution guard"]
    Intent --> Guard
    Guard --> TtsDecision{Server TTS requested?}
    TtsDecision -->|No| BrowserSpeech["Return text for browser speech"]
    TtsDecision -->|Yes| ServerAudio["Generate audio_url"]
    BrowserSpeech --> Response([VoicePipelineResponse])
    ServerAudio --> Response
```

## Quick Start

### 1. Create Environment File

```bash
cp .env.example .env
```

If `.env` already exists, review it instead of overwriting it.

### 2. Start Services

```bash
docker compose up --build
```

This starts:

| Service | URL / port | Role |
| --- | --- | --- |
| `voice-ai-service` | `http://localhost:8000` | FastAPI app and browser UI. |
| `ollama` | `http://localhost:11434` | Local LLM runtime. |
| `rabbitmq` | `localhost:5672` | AMQP event broker. |
| RabbitMQ Management | `http://localhost:15672` | Queue and exchange inspection. |

RabbitMQ management credentials:

```text
username: guest
password: guest
```

### 3. Pull The Ollama Model

The model must match `OLLAMA_MODEL` in `.env`. The example environment uses `qwen2.5:3b`:

```bash
docker compose exec ollama ollama pull qwen2.5:3b
```

You can also use the Make target with an explicit model:

```bash
OLLAMA_MODEL=qwen2.5:3b make pull-model
```

### 4. Open The UI

```text
http://localhost:8000
```

Recommended smoke test:

1. Set `Mode` to `chat_only`.
2. Leave `توليد ملف صوت من السيرفر` unchecked for the fastest response.
3. Send a text message from "Text Chat / Intent Test".
4. Record a short voice message.
5. Inspect `timings_ms` and the raw response JSON in the UI.

## Configuration

### Recommended Local `.env`

```env
ASR_PROVIDER=faster_whisper
FASTER_WHISPER_MODEL=small
FASTER_WHISPER_LANGUAGE=ar
FASTER_WHISPER_BEAM_SIZE=1

AI_PROVIDER=ollama
OLLAMA_MODEL=qwen2.5:3b
OLLAMA_CHAT_NUM_PREDICT=90
OLLAMA_NUM_PREDICT=220
OLLAMA_KEEP_ALIVE=10m

RABBITMQ_ENABLED=true
TTS_ENABLED=false
VOICE_AI_EXECUTION_ENABLED=false
```

### Important Variables

| Variable | Default / example | Purpose |
| --- | --- | --- |
| `APP_PORT` | `8000` | Local app port. |
| `LOG_LEVEL` | `INFO` | Runtime logging level. |
| `VOICE_AI_EXECUTION_ENABLED` | `false` | Must remain false for this POC. |
| `ASR_PROVIDER` | `faster_whisper` | Selects speech-to-text provider. |
| `FASTER_WHISPER_MODEL` | `small` | Whisper model size. `tiny` and `base` are faster. |
| `FASTER_WHISPER_LANGUAGE` | `ar` | Improves Arabic transcription. Empty enables auto-detection. |
| `AI_PROVIDER` | `ollama` | Selects AI provider. |
| `OLLAMA_BASE_URL` | `http://ollama:11434` | Ollama URL inside Docker Compose. |
| `OLLAMA_MODEL` | `qwen2.5:3b` | Local model used for replies and intent detection. |
| `RABBITMQ_ENABLED` | `true` | Enables event publishing. |
| `RABBITMQ_URL` | `amqp://guest:guest@rabbitmq:5672/` | RabbitMQ connection URL in Docker. |
| `TTS_ENABLED` | `false` | Enables backend TTS when true. |
| `TTS_PROVIDER` | `mock` | Backend TTS provider: `mock`, `piper`, or `openai`. |
| `OPENAI_API_KEY` | empty | Required only when using OpenAI providers. |

## API Reference

### Endpoints

| Endpoint | Method | Purpose |
| --- | --- | --- |
| `/` | `GET` | Serves the browser UI. |
| `/api/health` | `GET` | Returns active providers and runtime settings. |
| `/api/debug/rabbitmq` | `GET` | Checks exchange, queue, routing key, and broker connectivity. |
| `/api/chat/message` | `POST` | Text input path. Bypasses audio, preprocessing, VAD, and ASR. |
| `/api/voice/message` | `POST` | Voice input path. Runs the full audio pipeline. |

### Health Check

```bash
curl http://localhost:8000/api/health
```

Example response fields:

```json
{
  "status": "ok",
  "app": "voice-ai-poc-ollama",
  "execution_enabled": false,
  "asr_provider": "faster_whisper",
  "ai_provider": "ollama",
  "tts_enabled": false,
  "rabbitmq_enabled": true,
  "ollama_model": "qwen2.5:3b"
}
```

### Text Chat

Fast chat:

```bash
curl -X POST http://localhost:8000/api/chat/message \
  -F "text=قول اهلا" \
  -F "mode=chat_only" \
  -F "user_id=user_demo" \
  -F "skip_tts=true"
```

Intent detection:

```bash
curl -X POST http://localhost:8000/api/chat/message \
  -F "text=اعمل task لمراجعة invoice بكرة الساعة 10" \
  -F "mode=detect_intent_only" \
  -F "user_id=user_demo" \
  -F "skip_tts=true"
```

### Voice Message

```bash
curl -X POST http://localhost:8000/api/voice/message \
  -F "audio=@storage/input/example.webm" \
  -F "mode=chat_only" \
  -F "user_id=user_demo" \
  -F "skip_tts=true"
```

Voice request with ASR bypass:

```bash
curl -X POST http://localhost:8000/api/voice/message \
  -F "audio=@storage/input/example.webm" \
  -F "mode=detect_intent_only" \
  -F "user_id=user_demo" \
  -F "mock_transcript=اعمل task لمراجعة invoice بكرة الساعة 10" \
  -F "skip_tts=true"
```

### Response Shape

The API returns `VoicePipelineResponse`:

| Field | Meaning |
| --- | --- |
| `trace_id` | Correlation ID used in logs and RabbitMQ messages. |
| `session_id` | Conversation/session grouping. |
| `message_id` | Unique ID for the message. |
| `mode` | `chat_only` or `detect_intent_only`. |
| `execution_enabled` | Always false in this POC. |
| `vad` | VAD result, RMS, speech duration, and reason. |
| `transcript` | ASR result or text-input transcript. |
| `ai` | Reply text, detected intent, provider, model, and execution guard. |
| `rabbitmq` | Publish status, exchange, queue, routing key, or error. |
| `tts` | TTS status, provider, model, generated file path, or error. |
| `timings_ms` | Per-stage latency measurements. |
| `errors` | Recoverable pipeline errors returned to the UI. |

## RabbitMQ Event Contract

RabbitMQ is an audit and integration stream. It is not a task executor.

| Setting | Default |
| --- | --- |
| Exchange | `voice.events` |
| Queue | `voice.ai.events` |
| Routing key | `voice.intent.detected` |

Events are published when:

- `mode=detect_intent_only`
- or the AI result sets `should_publish_event=true`

Example event:

```json
{
  "event_id": "evt_x",
  "event_type": "voice.intent.detected",
  "source": "voice-ai-service",
  "timestamp": "2026-07-09T10:30:00+00:00",
  "trace_id": "trace_x",
  "session_id": "voice_sess_x",
  "message_id": "voice_msg_x",
  "user_id": "user_demo",
  "mode": "detect_intent_only",
  "transcript": {
    "text": "اعمل task لمراجعة invoice بكرة",
    "language": "ar",
    "confidence": 0.92,
    "provider": "faster_whisper",
    "model": "small"
  },
  "ai": {
    "reply_text": "تمام، سجلت الـ intent فقط ومفيش أي action اتنفذ.",
    "detected_intent": {
      "name": "create_task",
      "confidence": 0.78,
      "requires_confirmation": false,
      "risk_level": "low"
    },
    "should_publish_event": true,
    "execution_allowed": false,
    "execution_status": "not_executed",
    "provider": "ollama",
    "model": "qwen2.5:3b"
  },
  "execution_status": "not_executed"
}
```

Consume events locally:

```bash
RABBITMQ_URL=amqp://guest:guest@localhost:5672/ python scripts/consume_events.py
```

Or inspect them in RabbitMQ Management:

```text
http://localhost:15672
```

## Storage Layout

Docker Compose mounts `./storage:/app/storage`, so generated files persist on the host.

| Directory | Contents |
| --- | --- |
| `storage/input` | Original uploaded browser audio, usually `.webm`. |
| `storage/processed` | Normalized WAV files used by VAD and ASR. |
| `storage/output` | Server-generated TTS audio files. |
| `storage/piper` | Piper voice model and config files. |

## Operations

### Docker

```bash
docker compose up --build
docker compose up -d --build
docker compose down
docker compose ps
docker compose logs -f voice-ai-service
```

### Makefile

```bash
make setup
make up
make down
make logs
make health
OLLAMA_MODEL=qwen2.5:3b make pull-model
make ollama-list
```

### Local Non-Docker Run

Docker is recommended because it includes RabbitMQ and Ollama. If you run the FastAPI app directly on the host:

1. Install FFmpeg.
2. Install and run Ollama.
3. Run RabbitMQ locally or set `RABBITMQ_ENABLED=false`.
4. Create the Python environment.

```bash
make setup
```

5. Configure host service URLs.

```env
OLLAMA_BASE_URL=http://localhost:11434
RABBITMQ_URL=amqp://guest:guest@localhost:5672/
```

6. Run the app.

```bash
make run
```

## TTS Options

### Option A: Browser Speech

Recommended for demos and low latency.

```env
TTS_ENABLED=false
```

Behavior:

- Backend returns text quickly.
- Browser speaks `ai.reply_text` using `speechSynthesis`.
- No audio file is saved.

### Option B: Local Piper

Use when the backend must generate a WAV file.

```env
TTS_ENABLED=true
TTS_PROVIDER=piper
TTS_RESPONSE_FORMAT=wav
PIPER_BIN=piper
PIPER_MODEL_PATH=storage/piper/ar_JO-kareem-medium.onnx
PIPER_CONFIG_PATH=storage/piper/ar_JO-kareem-medium.onnx.json
PIPER_TIMEOUT_SECONDS=60
```

Download an Arabic Piper voice model:

```bash
docker compose exec voice-ai-service \
  python -m piper.download_voices --download-dir storage/piper ar_JO-kareem-medium
```

Restart the service:

```bash
docker compose up -d --build voice-ai-service
```

Then enable `توليد ملف صوت من السيرفر` in the UI.

### Option C: OpenAI TTS

Use only when cloud TTS is acceptable:

```env
TTS_ENABLED=true
TTS_PROVIDER=openai
OPENAI_API_KEY=...
TTS_MODEL=gpt-4o-mini-tts
TTS_VOICE=coral
TTS_RESPONSE_FORMAT=mp3
```

## Performance Guide

For lowest latency on CPU:

```env
FASTER_WHISPER_BEAM_SIZE=1
OLLAMA_CHAT_NUM_PREDICT=90
OLLAMA_KEEP_ALIVE=10m
```

Use:

```text
Mode = chat_only
Server TTS checkbox = unchecked
```

Common tradeoffs:

| Change | Result |
| --- | --- |
| `FASTER_WHISPER_MODEL=tiny` | Fastest ASR, lower accuracy. |
| `FASTER_WHISPER_MODEL=base` | Good speed/quality baseline. |
| `FASTER_WHISPER_MODEL=small` | Better Arabic, slower ASR. |
| `OLLAMA_MODEL=qwen2.5:1.5b` | Faster AI, lower quality than 3B. |
| `OLLAMA_MODEL=qwen2.5:3b` | Better multilingual quality, slower on CPU. |
| Server TTS unchecked | Fastest voice reply through browser speech. |
| Server TTS checked | Saves a playable audio file, but adds latency. |

First request after startup is slower because faster-whisper, Ollama, and optionally Piper need to warm up.

## Troubleshooting

### Ollama Model Not Found

Symptom:

```text
Ollama error ... model not found
```

Fix:

```bash
docker compose exec ollama ollama pull qwen2.5:3b
docker compose exec ollama ollama list
```

Make sure the pulled model matches `.env`:

```env
OLLAMA_MODEL=qwen2.5:3b
```

### No Speech Detected

Lower the VAD thresholds if quiet speech is rejected:

```env
VAD_MIN_RMS=80
VAD_MIN_SPEECH_MS=100
```

Restart:

```bash
docker compose up -d --build voice-ai-service
```

### Bad Arabic Transcription

Try:

```env
FASTER_WHISPER_MODEL=small
FASTER_WHISPER_LANGUAGE=ar
VAD_MIN_RMS=120
VAD_MIN_SPEECH_MS=150
```

If speed matters more than accuracy:

```env
FASTER_WHISPER_MODEL=base
```

### RabbitMQ Publish Failed

Check:

```bash
curl http://localhost:8000/api/debug/rabbitmq
docker compose logs rabbitmq
```

RabbitMQ failures do not stop the UI response. The error appears under `rabbitmq.error`.

### Browser Does Not Speak

Possible causes:

- Browser autoplay is blocked until the user interacts with the page.
- No Arabic browser voice is installed.
- `تشغيل الرد صوتيًا تلقائيًا` is unchecked.

Fix:

- Click the page once and retry.
- Test in Chrome or Edge.
- Enable server TTS if browser voices are not acceptable.

### TTS Generated False

Check the response:

```json
{
  "tts": {
    "generated": false,
    "provider": "piper",
    "error": "..."
  }
}
```

Common causes:

- `TTS_ENABLED=false`
- UI sent `skip_tts=true`
- Piper model file is missing
- `PIPER_CONFIG_PATH` points to a missing file

## Project Structure

```text
voice-ai/
├── app/
│   ├── api/
│   │   └── routes.py
│   ├── models/
│   │   └── schemas.py
│   ├── services/
│   │   ├── ai.py
│   │   ├── asr.py
│   │   ├── gateway.py
│   │   ├── preprocessing.py
│   │   ├── rabbitmq.py
│   │   ├── storage.py
│   │   ├── tts.py
│   │   └── vad.py
│   ├── static/
│   │   ├── app.js
│   │   ├── index.html
│   │   └── styles.css
│   ├── config.py
│   └── main.py
├── docs/
│   └── architecture.md
├── scripts/
│   ├── consume_events.py
│   └── test_with_file.py
├── docker-compose.yml
├── Dockerfile
├── Makefile
├── requirements.txt
└── .env.example
```

## Development Checks

Run these after code changes:

```bash
python -m compileall app
node --check app/static/app.js
curl http://localhost:8000/api/health
```

Recommended manual tests:

1. Text chat with `chat_only`.
2. Text intent detection with `detect_intent_only`.
3. Voice chat with server TTS unchecked.
4. Voice chat with server TTS checked if Piper is configured.
5. RabbitMQ event inspection for `detect_intent_only`.
