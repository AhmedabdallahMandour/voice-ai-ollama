from __future__ import annotations
import json
import requests
from openai import OpenAI
from app.config import Settings
from app.models.schemas import AiResult, DetectedIntent, IntentEntities


AI_JSON_SCHEMA = {
    'name': 'voice_ai_detection_result',
    'strict': True,
    'schema': {
        'type': 'object',
        'additionalProperties': False,
        'properties': {
            'reply_text': {'type': 'string'},
            'detected_intent': {
                'type': 'object',
                'additionalProperties': False,
                'properties': {
                    'name': {
                        'type': 'string',
                        'enum': [
                            'general_chat',
                            'create_task',
                            'create_note',
                            'search_file',
                            'summarize_notifications',
                            'create_calendar_event',
                            'ask_knowledge_center',
                            'unknown',
                        ],
                    },
                    'confidence': {'type': 'number'},
                    'entities': {
                        'type': 'object',
                        'additionalProperties': False,
                        'properties': {
                            'title': {'type': ['string', 'null']},
                            'assignee': {'type': ['string', 'null']},
                            'date': {'type': ['string', 'null']},
                            'time': {'type': ['string', 'null']},
                            'object_type': {'type': ['string', 'null']},
                            'object_id': {'type': ['string', 'null']},
                            'raw_target': {'type': ['string', 'null']},
                        },
                        'required': ['title', 'assignee', 'date', 'time', 'object_type', 'object_id', 'raw_target'],
                    },
                    'requires_confirmation': {'type': 'boolean'},
                    'risk_level': {'type': 'string', 'enum': ['none', 'low', 'medium', 'high']},
                },
                'required': ['name', 'confidence', 'entities', 'requires_confirmation', 'risk_level'],
            },
            'should_publish_event': {'type': 'boolean'},
            'execution_allowed': {'type': 'boolean'},
            'execution_status': {'type': 'string', 'enum': ['not_executed']},
        },
        'required': ['reply_text', 'detected_intent', 'should_publish_event', 'execution_allowed', 'execution_status'],
    },
}


class AiService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = OpenAI(api_key=settings.openai_api_key) if settings.has_openai_key else None

    def analyze(self, transcript: str, mode: str, user_id: str | None, session_id: str) -> AiResult:
        provider = self.settings.ai_provider.strip().lower()
        if provider == 'ollama':
            result = self._ollama_result(transcript, mode=mode, user_id=user_id, session_id=session_id)
        elif provider == 'mock':
            result = self._mock_result(transcript, mode=mode)
        elif provider == 'openai':
            if not self.client:
                result = self._error_result(transcript, 'AI_PROVIDER=openai but OPENAI_API_KEY is missing.', provider='openai_error')
            else:
                result = self._openai_result(transcript, mode=mode, user_id=user_id, session_id=session_id)
        else:
            result = self._error_result(transcript, f'Unsupported AI_PROVIDER={self.settings.ai_provider}', provider='ai_error')
        return self._apply_poc_guards(result, transcript, mode)

    def _system_prompt(self) -> str:
        return (
            'You are NEU Voice AI POC for an Egyptian Arabic/English ERP assistant. '
            'Reply in Egyptian Arabic, keeping common ERP terms in English when useful. '
            'Never execute business actions. Only detect intent and reply. '
            'execution_allowed=false and execution_status=not_executed always. '
            'ASR may be noisy: task/تاسك/تسك mean task, invoice/فاتورة/فوتير mean invoice. '
            'Return only valid JSON matching the schema.'
        )

    def _chat_system_prompt(self) -> str:
        return (
            'You are NEU Voice AI. Reply briefly in Egyptian Arabic. '
            'Keep common ERP terms in English when useful. Do not execute any action.'
        )

    def _user_payload(self, transcript: str, mode: str, user_id: str | None, session_id: str) -> dict:
        return {
            'mode': mode,
            'user_id': user_id,
            'session_id': session_id,
            'transcript': transcript,
            'allowed_behavior': 'chat and intent detection only; no execution',
        }

    def _looks_like_task_intent(self, transcript: str) -> bool:
        text = (transcript or '').lower()
        task_words = ['task', 'تاسك', 'تسك', 'مهمة', 'اعمل', 'اعملي', 'تعمل', 'create']
        invoice_words = ['invoice', 'فاتورة', 'فطورة', 'فوتير', 'فوترة', 'الفاتورة']
        time_words = ['بكرة', 'غدا', 'غدًا', 'الساعة', '10', 'ten']
        return any(w in text for w in task_words) and (any(w in text for w in invoice_words) or any(w in text for w in time_words))

    def _apply_poc_guards(self, result: AiResult, transcript: str, mode: str) -> AiResult:
        # Absolute guard: this POC never executes business actions.
        result.execution_allowed = False
        result.execution_status = 'not_executed'

        # In detect mode, always publish so RabbitMQ becomes an audit/debug stream too.
        if mode == 'detect_intent_only':
            result.should_publish_event = True

        # Small local models can miss intent when ASR is noisy. Add a deterministic POC guard.
        if mode != 'chat_only' and self._looks_like_task_intent(transcript):
            if result.detected_intent.name in ['general_chat', 'unknown', '', None]:
                result.detected_intent.name = 'create_task'
                result.detected_intent.confidence = max(result.detected_intent.confidence or 0.0, 0.65)
                result.detected_intent.risk_level = 'low'
                result.detected_intent.requires_confirmation = False
                result.detected_intent.entities.raw_target = transcript
                if not result.detected_intent.entities.title:
                    result.detected_intent.entities.title = transcript
            result.should_publish_event = True
            if result.detected_intent.name == 'create_task':
                result.reply_text = (
                    f'تمام، فهمت إنك غالبًا عايز تعمل task مرتبط بفاتورة من الكلام ده: "{transcript}". '
                    'سجلت الـ intent فقط في RabbitMQ، ومفيش أي action اتنفذ.'
                )

        if self._contains_disallowed_language(result.reply_text):
            result.reply_text = self._force_arabic_fallback_reply(transcript)
        return result

    def _contains_disallowed_language(self, text: str) -> bool:
        # Guard against small local models drifting into Russian/Cyrillic output.
        return any('\u0400' <= ch <= '\u04FF' for ch in text or '')

    def _force_arabic_fallback_reply(self, transcript: str) -> str:
        return (
            f'تمام، وصلتني الرسالة: "{transcript}". '
            'هتعامل معها كـ chat/intent detection فقط، ومفيش أي action اتنفذ.'
        )

    def _ollama_result(self, transcript: str, mode: str, user_id: str | None, session_id: str) -> AiResult:
        if mode == 'chat_only':
            return self._ollama_chat_result(transcript)

        url = self.settings.ollama_base_url.rstrip('/') + '/api/chat'
        payload = {
            'model': self.settings.ollama_model,
            'stream': False,
            'format': AI_JSON_SCHEMA['schema'],
            'keep_alive': self.settings.ollama_keep_alive,
            'options': {
                'temperature': 0.0,
                'top_p': 0.8,
                'num_predict': self.settings.ollama_num_predict,
            },
            'messages': [
                {'role': 'system', 'content': self._system_prompt()},
                {'role': 'user', 'content': json.dumps(self._user_payload(transcript, mode, user_id, session_id), ensure_ascii=False)},
            ],
        }
        try:
            response = requests.post(url, json=payload, timeout=self.settings.ollama_timeout_seconds)
            response.raise_for_status()
            data = response.json()
            content = (data.get('message') or {}).get('content') or '{}'
            parsed = json.loads(content)
            parsed['provider'] = 'ollama'
            parsed['model'] = self.settings.ollama_model
            parsed['execution_allowed'] = False
            parsed['execution_status'] = 'not_executed'
            result = AiResult.model_validate(parsed)
            if self._contains_disallowed_language(result.reply_text):
                result.reply_text = self._force_arabic_fallback_reply(transcript)
            if mode == 'chat_only':
                result.detected_intent.name = 'general_chat'
                result.detected_intent.confidence = 0.0
                result.detected_intent.entities = IntentEntities()
                result.detected_intent.requires_confirmation = False
                result.detected_intent.risk_level = 'none'
            return result
        except Exception as exc:
            return self._error_result(
                transcript,
                f'Ollama error: {exc}. Make sure Ollama is running and model is pulled: ollama pull {self.settings.ollama_model}',
                provider='ollama_error',
            )

    def _ollama_chat_result(self, transcript: str) -> AiResult:
        url = self.settings.ollama_base_url.rstrip('/') + '/api/chat'
        payload = {
            'model': self.settings.ollama_model,
            'stream': False,
            'keep_alive': self.settings.ollama_keep_alive,
            'options': {
                'temperature': 0.2,
                'top_p': 0.8,
                'num_predict': self.settings.ollama_chat_num_predict,
            },
            'messages': [
                {'role': 'system', 'content': self._chat_system_prompt()},
                {'role': 'user', 'content': transcript},
            ],
        }
        try:
            response = requests.post(url, json=payload, timeout=self.settings.ollama_timeout_seconds)
            response.raise_for_status()
            data = response.json()
            reply = ((data.get('message') or {}).get('content') or '').strip()
            if not reply or self._contains_disallowed_language(reply):
                reply = self._force_arabic_fallback_reply(transcript)
            return AiResult(
                reply_text=reply,
                detected_intent=DetectedIntent(name='general_chat', confidence=0.0),
                should_publish_event=False,
                execution_allowed=False,
                execution_status='not_executed',
                provider='ollama',
                model=self.settings.ollama_model,
            )
        except Exception as exc:
            return self._error_result(
                transcript,
                f'Ollama error: {exc}. Make sure Ollama is running and model is pulled: ollama pull {self.settings.ollama_model}',
                provider='ollama_error',
            )

    def _openai_result(self, transcript: str, mode: str, user_id: str | None, session_id: str) -> AiResult:
        response = self.client.chat.completions.create(
            model=self.settings.ai_model,
            messages=[
                {'role': 'system', 'content': self._system_prompt()},
                {'role': 'user', 'content': json.dumps(self._user_payload(transcript, mode, user_id, session_id), ensure_ascii=False)},
            ],
            temperature=0.2,
            response_format={'type': 'json_schema', 'json_schema': AI_JSON_SCHEMA},
        )
        content = response.choices[0].message.content or '{}'
        parsed = json.loads(content)
        parsed['provider'] = 'openai'
        parsed['model'] = self.settings.ai_model
        parsed['execution_allowed'] = False
        parsed['execution_status'] = 'not_executed'
        return AiResult.model_validate(parsed)

    def _error_result(self, transcript: str, error: str, provider: str = 'ai_error') -> AiResult:
        return AiResult(
            reply_text=(
                f'وصلني الكلام ده: "{transcript}". لكن حصلت مشكلة في طبقة الـ AI: {error} '
                'لم يتم تنفيذ أي action.'
            ),
            detected_intent=DetectedIntent(
                name='unknown',
                confidence=0.0,
                entities=IntentEntities(raw_target=transcript),
                requires_confirmation=False,
                risk_level='none',
            ),
            should_publish_event=True,
            execution_allowed=False,
            execution_status='not_executed',
            provider=provider,
            model=None,
        )

    def _mock_result(self, transcript: str, mode: str = 'detect_intent_only', provider: str = 'mock') -> AiResult:
        text = transcript.lower()
        intent_name = 'general_chat'
        confidence = 0.55
        entities = IntentEntities(raw_target=transcript)

        if mode != 'chat_only':
            if any(word in text for word in ['task', 'تاسك', 'مهمة', 'اعمل']):
                intent_name = 'create_task'
                confidence = 0.78
                entities.title = transcript
            elif any(word in text for word in ['note', 'نوت', 'ملاحظة']):
                intent_name = 'create_note'
                confidence = 0.72
                entities.title = transcript
            elif any(word in text for word in ['file', 'فايل', 'ملف']):
                intent_name = 'search_file'
                confidence = 0.70
                entities.raw_target = transcript
            elif any(word in text for word in ['notification', 'اشعار', 'إشعار', 'نوتيفيكيشن']):
                intent_name = 'summarize_notifications'
                confidence = 0.70

        reply = (
            f'تمام، وصلتني الرسالة: "{transcript}". '
            f'لو فيها intent فأنا هسجله فقط في RabbitMQ بدون تنفيذ أي action.'
        )

        return AiResult(
            reply_text=reply,
            detected_intent=DetectedIntent(
                name=intent_name,
                confidence=confidence,
                entities=entities,
                requires_confirmation=False,
                risk_level='low' if intent_name != 'general_chat' else 'none',
            ),
            should_publish_event=True,
            execution_allowed=False,
            execution_status='not_executed',
            provider=provider,
            model=None,
        )
