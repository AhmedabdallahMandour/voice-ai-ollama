# Voice AI POC - Local First with Ollama

End-to-end proof of concept for a voice assistant pipeline:

```text
Browser UI -> FastAPI Voice Gateway -> FFmpeg -> VAD -> faster-whisper -> Ollama -> RabbitMQ -> optional TTS -> UI voice playback
```

The project is local-first. The default core flow uses:

| Layer | Default local component |
|---|---|
| Browser recording and playback | Static UI in `app/static` |
| API gateway | FastAPI |
| Audio normalization | FFmpeg |
| Voice activity detection | Simple energy-based VAD |
| Speech-to-text | `faster-whisper` |
| AI reply and intent detection | Ollama |
| Event/audit stream | RabbitMQ |
| Text-to-speech | Browser speech by default, Piper optional |

OpenAI is optional and only used if you explicitly configure OpenAI providers and `OPENAI_API_KEY`.

Business execution is intentionally disabled:

```env
VOICE_AI_EXECUTION_ENABLED=false
```

Even when the user says something like "create a task", the system only detects intent, publishes an event, and returns a response. It does not create tasks, invoices, files, or calendar events.

---

## Quick Start

### 1. Create `.env`

```bash
cp .env.example .env
```

If `.env` already exists, review it instead of overwriting it.

### 2. Start Docker services

```bash
docker compose up --build
```

This starts:

| Service | URL / port | Role |
|---|---|---|
| `voice-ai-service` | `http://localhost:8000` | FastAPI app and UI |
| `ollama` | `http://localhost:11434` | Local LLM runtime |
| `rabbitmq` | `localhost:5672` | AMQP event broker |
| RabbitMQ Management UI | `http://localhost:15672` | Queue/exchange inspection |

RabbitMQ Management login:

```text
username: guest
password: guest
```

### 3. Pull an Ollama model

In another terminal:

```bash
docker compose exec ollama ollama pull qwen2.5:3b
```

Or:

```bash
make pull-model
```

The model name must match `OLLAMA_MODEL` in `.env`.

### 4. Open the UI

```text
http://localhost:8000
```

Recommended first test:

1. Keep `Mode` as `chat_only`.
2. Leave `توليد ملف صوت من السيرفر` unchecked for fastest voice response.
3. Type a text message in "Text Chat / Intent Test".
4. Click "Send Text Message".
5. Then test a real recording in "Voice Message".

---

## What The UI Controls Mean

| UI control | Role |
|---|---|
| `User ID` | Sent with the request and included in RabbitMQ events. |
| `Session ID optional` | Lets you group messages under the same session. If empty, the backend generates one. |
| `Mode` | Selects fast chat or structured intent detection. |
| `Mock transcript optional` | Skips ASR for voice requests and uses the provided text as the transcript. Useful for testing AI/RabbitMQ without transcription quality issues. |
| `تشغيل الرد صوتيًا تلقائيًا` | Automatically plays the assistant reply as voice in the browser. |
| `توليد ملف صوت من السيرفر` | Calls backend TTS, usually Piper, and waits for a generated WAV/MP3 file. Leave unchecked for lower latency. |
| `Timings` | Shows how long each backend stage took: preprocessing, VAD, ASR, AI, RabbitMQ, and TTS. |

---

## Modes

### `chat_only`

Use this for the fastest voice conversation.

Role:

- Transcribes voice input.
- Sends the transcript to Ollama.
- Returns a short assistant reply.
- Does not force RabbitMQ publishing unless the AI result requests it.
- Uses a faster non-JSON Ollama path to reduce latency.

Best for:

- Talking to the assistant.
- Demoing voice-in / voice-out behavior.
- Reducing response time.

### `detect_intent_only`

Use this when you want structured intent detection and RabbitMQ events.

Role:

- Transcribes voice input.
- Sends transcript to Ollama with a JSON schema.
- Detects intents such as `create_task`, `create_note`, `search_file`, and `create_calendar_event`.
- Publishes an event to RabbitMQ.
- Still does not execute any business action.

Best for:

- Testing the future integration contract.
- Inspecting RabbitMQ events.
- Validating intent detection.

---

## Full Pipeline

### Voice request flow

```text
1. Browser records audio/webm with MediaRecorder.
2. UI sends POST /api/voice/message.
3. VoiceGateway saves the raw upload in storage/input.
4. FFmpeg normalizes audio to WAV, mono, 16 kHz in storage/processed.
5. Energy VAD checks if the audio contains enough speech.
6. faster-whisper transcribes the processed WAV.
7. Ollama generates either:
   - a fast chat reply for chat_only
   - structured JSON for detect_intent_only
8. RabbitMQ receives an event when publishing is enabled.
9. TTS is either:
   - skipped so the browser speaks the reply quickly
   - generated on the server with Piper/OpenAI and returned as audio_url
10. UI renders transcript, AI reply, intent, RabbitMQ status, TTS status, timings, and raw JSON.
```

### Text request flow

```text
1. UI sends POST /api/chat/message with text.
2. Backend bypasses audio, preprocessing, VAD, and ASR.
3. The text is treated as the transcript.
4. Ollama returns a reply or structured intent.
5. RabbitMQ and TTS follow the same rules as voice requests.
```

---

## Component Roles

### Browser UI - `app/static`

Files:

```text
app/static/index.html
app/static/app.js
app/static/styles.css
```

Role:

- Records microphone audio through `MediaRecorder`.
- Sends text or audio requests to FastAPI.
- Shows transcript, reply, intent, RabbitMQ status, TTS status, timings, and raw response JSON.
- Plays backend-generated audio when `tts.audio_url` exists.
- Falls back to browser `speechSynthesis` when server TTS is skipped or unavailable.

Important behavior:

- Fastest path: leave server TTS unchecked. The server returns text quickly and the browser speaks it.
- Saved audio file path: enable server TTS to make Piper/OpenAI generate a file under `storage/output`.

### FastAPI routes - `app/api/routes.py`

Endpoints:

| Endpoint | Method | Role |
|---|---|---|
| `/` | `GET` | Serves the UI. |
| `/api/health` | `GET` | Shows active providers and important runtime settings. |
| `/api/debug/rabbitmq` | `GET` | Checks RabbitMQ connection, exchange, queue, and routing key. |
| `/api/chat/message` | `POST` | Text input path. Bypasses audio and ASR. |
| `/api/voice/message` | `POST` | Voice input path. Runs full audio pipeline. |

### Voice Gateway - `app/services/gateway.py`

Role:

- Orchestrates the whole pipeline.
- Creates `trace_id`, `session_id`, and `message_id`.
- Records `timings_ms` for each stage.
- Applies the hard guard that execution is always disabled.
- Builds and publishes RabbitMQ events.
- Returns a single `VoicePipelineResponse` to the UI.

### Storage - `app/services/storage.py`

Role:

- Saves uploaded browser audio to `storage/input`.
- Defines processed WAV paths in `storage/processed`.
- Defines TTS output paths in `storage/output`.
- Converts local TTS file paths into public `/storage/...` URLs.

Storage directories:

| Directory | Contents |
|---|---|
| `storage/input` | Original uploaded audio, usually `.webm`. |
| `storage/processed` | Normalized WAV files used by VAD and ASR. |
| `storage/output` | Generated TTS audio files. |
| `storage/piper` | Piper voice model files. |

The Docker compose file mounts `./storage:/app/storage`, so these files persist on your machine.

### Audio Preprocessing - `app/services/preprocessing.py`

Role:

- Uses FFmpeg.
- Converts uploaded audio into:
  - WAV format
  - mono channel
  - 16 kHz sample rate

Why:

- VAD and ASR work more predictably on normalized audio.

### VAD - `app/services/vad.py`

Role:

- Performs a simple no-download energy-based voice activity detection.
- Prevents empty or silent recordings from going through expensive ASR/AI stages.

Important settings:

```env
VAD_ENABLED=true
VAD_MIN_RMS=120
VAD_MIN_SPEECH_MS=150
```

If quiet speech is rejected, lower `VAD_MIN_RMS`.

### ASR - `app/services/asr.py`

Role:

- Converts speech audio into text.
- Default provider is `faster_whisper`.
- Supports `mock_transcript` to bypass ASR during testing.
- Supports OpenAI transcription only if configured.

Important settings:

```env
ASR_PROVIDER=faster_whisper
FASTER_WHISPER_MODEL=small
FASTER_WHISPER_DEVICE=cpu
FASTER_WHISPER_COMPUTE_TYPE=int8
FASTER_WHISPER_LANGUAGE=ar
FASTER_WHISPER_BEAM_SIZE=1
```

Model choices:

| Model | Speed | Accuracy | Notes |
|---|---|---|---|
| `tiny` | Fastest | Lowest | Good for quick latency tests. |
| `base` | Fast | Medium | Good first baseline. |
| `small` | Slower | Better | Better Arabic quality. Current `.env.example` uses this. |

Performance note:

- First request after startup is slower because the model warms up.
- The app caches the loaded Whisper model in memory, so later requests are faster.

### AI - `app/services/ai.py`

Role:

- Sends transcripts to Ollama by default.
- Produces Egyptian Arabic replies.
- Keeps common business terms in English when useful.
- Applies guardrails so no business execution is allowed.
- Detects intent in `detect_intent_only` mode.

Important settings:

```env
AI_PROVIDER=ollama
OLLAMA_BASE_URL=http://ollama:11434
OLLAMA_MODEL=qwen2.5:3b
OLLAMA_TIMEOUT_SECONDS=120
OLLAMA_NUM_PREDICT=220
OLLAMA_CHAT_NUM_PREDICT=90
OLLAMA_KEEP_ALIVE=10m
```

What the two prediction settings mean:

| Setting | Used by | Role |
|---|---|---|
| `OLLAMA_CHAT_NUM_PREDICT` | `chat_only` | Keeps chat replies short and fast. |
| `OLLAMA_NUM_PREDICT` | `detect_intent_only` | Allows enough tokens for structured JSON. |

Good model options:

| Model | Notes |
|---|---|
| `qwen2.5:1.5b` | Faster, lighter, good for demos. |
| `qwen2.5:3b` | Better Arabic/multilingual quality, slower on CPU. |
| `llama3.2:1b` | Very small and fast, weaker Arabic support. |
| `gemma3:1b` | Small, useful for simple chat. |

### RabbitMQ - `app/services/rabbitmq.py`

Role:

- Publishes voice/intent events to an audit/event stream.
- Does not execute business actions.
- Does not block the UI response if publishing fails; the error is returned in `rabbitmq.error`.

Default contract:

```env
RABBITMQ_ENABLED=true
RABBITMQ_URL=amqp://guest:guest@rabbitmq:5672/
VOICE_EVENTS_EXCHANGE=voice.events
VOICE_EVENTS_QUEUE=voice.ai.events
VOICE_EVENTS_ROUTING_KEY=voice.intent.detected
```

When events are published:

- `detect_intent_only` always publishes for audit/debug visibility.
- `chat_only` usually does not publish unless `should_publish_event` is true.

### TTS - `app/services/tts.py`

Role:

- Converts AI reply text into audio when backend TTS is enabled and not skipped.
- Supports:
  - `mock`
  - `piper`
  - `openai`

Fast default behavior:

- UI sends `skip_tts=true` when "توليد ملف صوت من السيرفر" is unchecked.
- Backend returns the text reply without waiting for Piper.
- Browser speaks the reply using `speechSynthesis`.

Server-generated audio behavior:

- UI sends `skip_tts=false` when server TTS is checked.
- Backend generates an audio file.
- Response includes `tts.audio_url`.
- UI plays the file with an `<audio>` element.

---

## API Usage

### Health

```bash
curl http://localhost:8000/api/health
```

Example fields:

```json
{
  "status": "ok",
  "execution_enabled": false,
  "asr_provider": "faster_whisper",
  "ai_provider": "ollama",
  "tts_enabled": true,
  "tts_provider": "piper",
  "faster_whisper_model": "small",
  "faster_whisper_beam_size": 1,
  "ollama_model": "qwen2.5:3b",
  "ollama_chat_num_predict": 90
}
```

### RabbitMQ debug

```bash
curl http://localhost:8000/api/debug/rabbitmq
```

### Text chat request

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

### Voice request

```bash
curl -X POST http://localhost:8000/api/voice/message \
  -F "audio=@storage/input/example.webm" \
  -F "mode=chat_only" \
  -F "user_id=user_demo" \
  -F "skip_tts=true"
```

Voice request with mock transcript:

```bash
curl -X POST http://localhost:8000/api/voice/message \
  -F "audio=@storage/input/example.webm" \
  -F "mode=detect_intent_only" \
  -F "user_id=user_demo" \
  -F "mock_transcript=اعمل task لمراجعة invoice بكرة الساعة 10" \
  -F "skip_tts=true"
```

### Response shape

The API returns `VoicePipelineResponse`:

| Field | Role |
|---|---|
| `trace_id` | Correlation ID for logs/events. |
| `session_id` | Conversation/session grouping. |
| `message_id` | Individual message ID. |
| `mode` | `chat_only` or `detect_intent_only`. |
| `execution_enabled` | Always false in this POC. |
| `vad` | Speech detection result. |
| `transcript` | ASR or text-input transcript. |
| `ai` | Reply text, detected intent, provider, model, guard status. |
| `rabbitmq` | Publish result or error. |
| `tts` | TTS status and optional `audio_url`. |
| `timings_ms` | Per-layer timings for latency debugging. |
| `errors` | Pipeline errors that did not become HTTP failures. |

---

## Running And Operating

### Docker commands

```bash
docker compose up --build
docker compose up -d --build
docker compose down
docker compose logs -f voice-ai-service
docker compose ps
```

### Makefile shortcuts

```bash
make setup
make up
make down
make logs
make health
make pull-model
make ollama-list
```

### Consume RabbitMQ events

From the host, install dependencies first if you are not using Docker:

```bash
make setup
```

Then:

```bash
RABBITMQ_URL=amqp://guest:guest@localhost:5672/ python scripts/consume_events.py
```

Or inspect events in RabbitMQ Management:

```text
http://localhost:15672
```

### Test with an audio file

```bash
python scripts/test_with_file.py storage/input/your_audio.webm
```

With mock transcript:

```bash
python scripts/test_with_file.py storage/input/your_audio.webm \
  --mock-transcript "اعمل task لمراجعة invoice بكرة الساعة 10"
```

---

## TTS Setup

### Option A: Fast browser voice

This is the recommended default for demos.

Settings:

```env
TTS_ENABLED=false
```

Or if backend TTS is enabled, keep the UI checkbox "توليد ملف صوت من السيرفر" unchecked.

Behavior:

- Backend does not wait for server TTS.
- UI speaks `ai.reply_text` using the browser voice engine.
- No audio file is saved.

### Option B: Local Piper WAV files

Use this when you need a generated audio file from the backend.

`.env`:

```env
TTS_ENABLED=true
TTS_PROVIDER=piper
TTS_RESPONSE_FORMAT=wav
PIPER_BIN=piper
PIPER_MODEL_PATH=storage/piper/ar_JO-kareem-medium.onnx
PIPER_CONFIG_PATH=storage/piper/ar_JO-kareem-medium.onnx.json
PIPER_TIMEOUT_SECONDS=60
```

Download the Arabic Piper voice model:

```bash
docker compose exec voice-ai-service \
  python -m piper.download_voices --download-dir storage/piper ar_JO-kareem-medium
```

Then restart:

```bash
docker compose up -d --build voice-ai-service
```

In the UI, enable:

```text
توليد ملف صوت من السيرفر
```

Expected response:

```json
{
  "tts": {
    "enabled": true,
    "generated": true,
    "audio_url": "/storage/output/voice_msg_x.wav",
    "provider": "piper"
  }
}
```

### Option C: OpenAI TTS

Use only if you want cloud TTS:

```env
TTS_ENABLED=true
TTS_PROVIDER=openai
OPENAI_API_KEY=...
TTS_MODEL=gpt-4o-mini-tts
TTS_VOICE=coral
TTS_RESPONSE_FORMAT=mp3
```

---

## Performance Guide

For the lowest latency on CPU:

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

Typical timing after warm-up on this local POC:

```text
preprocessing ~= 0.1s
vad ~= 0.0s
asr ~= 1.5s to 2.5s
ai ~= 1.5s to 3.0s
rabbitmq ~= 0.0s when not publishing
tts = 0.0s when skipped
```

Server-side Piper can add several seconds:

```text
tts ~= 3s to 5s
```

Common performance tradeoffs:

| Change | Effect |
|---|---|
| `FASTER_WHISPER_MODEL=tiny` | Faster ASR, lower accuracy. |
| `FASTER_WHISPER_MODEL=small` | Better Arabic, slower ASR. |
| `OLLAMA_MODEL=qwen2.5:1.5b` | Faster AI, weaker than 3B. |
| `OLLAMA_MODEL=qwen2.5:3b` | Better quality, slower on CPU. |
| Server TTS unchecked | Fastest voice reply through browser speech. |
| Server TTS checked | Slower, but saves a playable audio file. |

First request after startup is slower because:

- faster-whisper warms up.
- Ollama may load the model into memory.
- Piper may initialize its runtime if server TTS is enabled.

---

## Environment Variables

### Core

| Variable | Role |
|---|---|
| `APP_NAME` | FastAPI app name. |
| `APP_HOST` | Host used by local non-Docker runs. |
| `APP_PORT` | Port used by local non-Docker runs. |
| `ENVIRONMENT` | Environment label. |
| `LOG_LEVEL` | Logging level. |
| `VOICE_AI_EXECUTION_ENABLED` | Must remain `false` in this POC. |

### Providers

| Variable | Values | Role |
|---|---|---|
| `ASR_PROVIDER` | `faster_whisper`, `mock`, `openai` | Selects speech-to-text provider. |
| `AI_PROVIDER` | `ollama`, `mock`, `openai` | Selects AI provider. |
| `TTS_PROVIDER` | `mock`, `piper`, `openai` | Selects backend TTS provider. |

### ASR

| Variable | Role |
|---|---|
| `FASTER_WHISPER_MODEL` | Whisper model size: `tiny`, `base`, `small`, etc. |
| `FASTER_WHISPER_DEVICE` | Usually `cpu` in this Docker setup. |
| `FASTER_WHISPER_COMPUTE_TYPE` | Usually `int8` for CPU performance. |
| `FASTER_WHISPER_LANGUAGE` | `ar` improves Arabic transcription. Empty enables auto-detection. |
| `FASTER_WHISPER_BEAM_SIZE` | Lower is faster. `1` is recommended for latency. |

### Ollama

| Variable | Role |
|---|---|
| `OLLAMA_BASE_URL` | Ollama API URL. Docker overrides it to `http://ollama:11434`. |
| `OLLAMA_MODEL` | Model name to use, e.g. `qwen2.5:3b`. |
| `OLLAMA_TIMEOUT_SECONDS` | HTTP timeout for AI calls. |
| `OLLAMA_NUM_PREDICT` | Token budget for structured intent JSON. |
| `OLLAMA_CHAT_NUM_PREDICT` | Token budget for fast chat replies. |
| `OLLAMA_KEEP_ALIVE` | Keeps model loaded in Ollama memory. |

### Audio and VAD

| Variable | Role |
|---|---|
| `STORAGE_DIR` | Root storage path. |
| `MAX_AUDIO_MB` | Upload size limit. |
| `PREPROCESS_TARGET_SAMPLE_RATE` | Target sample rate for FFmpeg output. |
| `PREPROCESS_TARGET_CHANNELS` | Target channel count. |
| `VAD_ENABLED` | Enables/disables VAD. |
| `VAD_MIN_RMS` | Speech energy threshold. |
| `VAD_MIN_SPEECH_MS` | Minimum speech duration. |

### RabbitMQ

| Variable | Role |
|---|---|
| `RABBITMQ_ENABLED` | Enables/disables event publishing. |
| `RABBITMQ_URL` | AMQP connection URL. |
| `RABBITMQ_CONNECT_TIMEOUT_SECONDS` | RabbitMQ connection timeout. |
| `VOICE_EVENTS_EXCHANGE` | Topic exchange name. |
| `VOICE_EVENTS_QUEUE` | Queue name. |
| `VOICE_EVENTS_ROUTING_KEY` | Routing key. |

### TTS

| Variable | Role |
|---|---|
| `TTS_ENABLED` | Enables backend TTS. |
| `TTS_RESPONSE_FORMAT` | `wav`, `mp3`, etc. |
| `PIPER_BIN` | Piper executable name/path. |
| `PIPER_MODEL_PATH` | Piper `.onnx` model path. |
| `PIPER_CONFIG_PATH` | Piper `.onnx.json` config path. |
| `PIPER_SPEAKER` | Optional speaker ID for multi-speaker models. |
| `PIPER_TIMEOUT_SECONDS` | Timeout for Piper generation. |
| `OPENAI_API_KEY` | Required only for OpenAI providers. |
| `TTS_MODEL` | OpenAI TTS model. |
| `TTS_VOICE` | OpenAI TTS voice. |

---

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
├── storage/
│   ├── input/
│   ├── output/
│   ├── piper/
│   └── processed/
├── docker-compose.yml
├── Dockerfile
├── Makefile
├── requirements.txt
└── .env.example
```

---

## Docker Architecture

### `voice-ai-service`

Builds from `Dockerfile`.

Role:

- Runs FastAPI with Uvicorn.
- Serves the static UI.
- Runs FFmpeg, faster-whisper, Ollama client calls, RabbitMQ publishing, and optional Piper TTS.

### `ollama`

Uses `ollama/ollama:latest`.

Role:

- Hosts the local LLM.
- Stores pulled models in the `ollama_data` Docker volume.

### `rabbitmq`

Uses `rabbitmq:3.13-management`.

Role:

- Provides AMQP broker and management UI.
- Stores/serves the POC event queue.

### Volumes

| Volume/mount | Role |
|---|---|
| `./storage:/app/storage` | Persists uploaded, processed, and TTS audio files. |
| `hf_cache:/root/.cache/huggingface` | Caches faster-whisper model downloads. |
| `ollama_data:/root/.ollama` | Persists Ollama models. |

---

## Local Non-Docker Run

Docker is recommended because it includes RabbitMQ and Ollama services.

If running the FastAPI app directly on the host:

1. Install FFmpeg.
2. Install and run Ollama.
3. Run RabbitMQ or set `RABBITMQ_ENABLED=false`.
4. Create a virtual environment:

```bash
make setup
```

5. Update `.env` for host services:

```env
OLLAMA_BASE_URL=http://localhost:11434
RABBITMQ_URL=amqp://guest:guest@localhost:5672/
```

6. Run:

```bash
make run
```

---

## Execution Safety

This POC never executes business actions.

The code enforces:

```json
{
  "execution_allowed": false,
  "execution_status": "not_executed"
}
```

That means:

- No task is created.
- No invoice is modified.
- No calendar event is inserted.
- No file is changed.
- No downstream business API is called.

RabbitMQ events are audit/debug messages only.

---

## Troubleshooting

### Ollama model not found

Symptom:

```text
Ollama error ... model not found
```

Fix:

```bash
docker compose exec ollama ollama pull qwen2.5:3b
docker compose exec ollama ollama list
```

Make sure the model matches:

```env
OLLAMA_MODEL=qwen2.5:3b
```

### Slow first request

Expected after restart.

Why:

- Whisper model warm-up.
- Ollama model loading.
- Piper initialization if server TTS is enabled.

Fix:

- Send one warm-up request.
- Use `chat_only`.
- Leave server TTS unchecked.
- Use a smaller Ollama or Whisper model if needed.

### Slow every request

Look at `timings_ms`.

| Slow field | Likely cause | Fix |
|---|---|---|
| `asr` | Whisper model too heavy | Use `tiny` or `base`, keep `BEAM_SIZE=1`. |
| `ai` | Ollama model too heavy | Use `qwen2.5:1.5b` or lower token settings. |
| `tts` | Server TTS enabled | Uncheck server TTS and use browser voice. |
| `rabbitmq` | Broker issue | Check `/api/debug/rabbitmq`. |

### No speech detected

Fix:

```env
VAD_MIN_RMS=80
VAD_MIN_SPEECH_MS=100
```

Then restart:

```bash
docker compose up -d --build voice-ai-service
```

### Bad Arabic transcription

Try:

```env
FASTER_WHISPER_MODEL=small
FASTER_WHISPER_LANGUAGE=ar
VAD_MIN_RMS=120
VAD_MIN_SPEECH_MS=150
```

If you need speed more than quality:

```env
FASTER_WHISPER_MODEL=base
```

### TTS generated false

Check response:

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

- `TTS_ENABLED=false`.
- UI sent `skip_tts=true`.
- Piper model file is missing.
- `PIPER_CONFIG_PATH` points to a missing file.

### RabbitMQ publish failed

Check:

```bash
curl http://localhost:8000/api/debug/rabbitmq
docker compose logs rabbitmq
```

RabbitMQ failures do not stop the UI response. The error appears under `rabbitmq.error`.

### Browser does not speak the response

Possible causes:

- Browser blocks autoplay until the user interacts with the page.
- Browser has no Arabic voice installed.
- `تشغيل الرد صوتيًا تلقائيًا` is unchecked.

Fix:

- Click the page/buttons once and retry.
- Test in Chrome/Edge.
- Enable server TTS if browser voices are not acceptable.

---

## Development Checklist

After code changes:

```bash
python -m compileall app
node --check app/static/app.js
docker compose up -d --build voice-ai-service
curl http://localhost:8000/api/health
```

Recommended manual tests:

1. Text chat with `chat_only`.
2. Text intent with `detect_intent_only`.
3. Voice chat with server TTS unchecked.
4. Voice chat with server TTS checked, if Piper is configured.
5. RabbitMQ event inspection for `detect_intent_only`.

---

## Useful Commands

```bash
# Start everything
docker compose up --build

# Start in background
docker compose up -d --build

# Rebuild only the FastAPI service
docker compose up -d --build voice-ai-service

# Show service logs
docker compose logs -f voice-ai-service

# Health
curl http://localhost:8000/api/health

# RabbitMQ debug
curl http://localhost:8000/api/debug/rabbitmq

# Pull Ollama model
docker compose exec ollama ollama pull qwen2.5:3b

# List Ollama models
docker compose exec ollama ollama list

# Download Piper Arabic voice
docker compose exec voice-ai-service \
  python -m piper.download_voices --download-dir storage/piper ar_JO-kareem-medium
```

---

## Current Recommended `.env`

For a balanced Arabic/English local POC:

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

# Fastest UI voice path:
TTS_ENABLED=false
```

For backend Piper audio files:

```env
TTS_ENABLED=true
TTS_PROVIDER=piper
TTS_RESPONSE_FORMAT=wav
PIPER_MODEL_PATH=storage/piper/ar_JO-kareem-medium.onnx
PIPER_CONFIG_PATH=storage/piper/ar_JO-kareem-medium.onnx.json
```
