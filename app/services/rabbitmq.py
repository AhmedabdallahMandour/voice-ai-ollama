from __future__ import annotations
import asyncio
import json
from typing import Any
import aio_pika
from aio_pika import Message, DeliveryMode, ExchangeType
from app.config import Settings
from app.models.schemas import RabbitPublishResult


class RabbitMqPublisher:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def check_connection(self) -> dict[str, Any]:
        if not self.settings.rabbitmq_enabled:
            return {
                'enabled': False,
                'ok': False,
                'url': self._safe_url(),
                'error': 'RabbitMQ is disabled by RABBITMQ_ENABLED=false',
            }

        try:
            connection = await asyncio.wait_for(
                aio_pika.connect_robust(self.settings.rabbitmq_url),
                timeout=self.settings.rabbitmq_connect_timeout_seconds,
            )
            async with connection:
                channel = await connection.channel(publisher_confirms=True)
                await channel.declare_exchange(
                    self.settings.voice_events_exchange,
                    ExchangeType.TOPIC,
                    durable=True,
                )
                queue = await channel.declare_queue(
                    self.settings.voice_events_queue,
                    durable=True,
                )
                await queue.bind(
                    await channel.get_exchange(self.settings.voice_events_exchange),
                    routing_key=self.settings.voice_events_routing_key,
                )
            return {
                'enabled': True,
                'ok': True,
                'url': self._safe_url(),
                'exchange': self.settings.voice_events_exchange,
                'queue': self.settings.voice_events_queue,
                'routing_key': self.settings.voice_events_routing_key,
            }
        except Exception as exc:
            return {
                'enabled': True,
                'ok': False,
                'url': self._safe_url(),
                'error': str(exc),
            }

    async def publish_voice_event(self, event: dict[str, Any]) -> RabbitPublishResult:
        if not self.settings.rabbitmq_enabled:
            return RabbitPublishResult(enabled=False, published=False)

        try:
            connection = await asyncio.wait_for(
                aio_pika.connect_robust(self.settings.rabbitmq_url),
                timeout=self.settings.rabbitmq_connect_timeout_seconds,
            )
            async with connection:
                channel = await connection.channel(publisher_confirms=True)
                exchange = await channel.declare_exchange(
                    self.settings.voice_events_exchange,
                    ExchangeType.TOPIC,
                    durable=True,
                )
                queue = await channel.declare_queue(
                    self.settings.voice_events_queue,
                    durable=True,
                )
                await queue.bind(exchange, routing_key=self.settings.voice_events_routing_key)
                body = json.dumps(event, ensure_ascii=False).encode('utf-8')
                message = Message(
                    body=body,
                    content_type='application/json',
                    delivery_mode=DeliveryMode.PERSISTENT,
                    correlation_id=event.get('trace_id'),
                    message_id=event.get('event_id'),
                    headers={
                        'event_type': event.get('event_type', 'voice.intent.detected'),
                        'source': event.get('source', 'voice-ai-service'),
                    },
                )
                await exchange.publish(message, routing_key=self.settings.voice_events_routing_key)

            return RabbitPublishResult(
                enabled=True,
                published=True,
                exchange=self.settings.voice_events_exchange,
                queue=self.settings.voice_events_queue,
                routing_key=self.settings.voice_events_routing_key,
            )
        except Exception as exc:
            # IMPORTANT for POC UX: RabbitMQ must not block the voice response.
            # The UI still receives transcript + AI reply, and the publish error is visible in JSON.
            return RabbitPublishResult(
                enabled=True,
                published=False,
                exchange=self.settings.voice_events_exchange,
                queue=self.settings.voice_events_queue,
                routing_key=self.settings.voice_events_routing_key,
                error=str(exc),
            )

    def _safe_url(self) -> str:
        return self.settings.rabbitmq_url.replace('guest:guest@', '***:***@')
