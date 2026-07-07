from __future__ import annotations
import asyncio
import json
import os
import aio_pika


async def main() -> None:
    rabbitmq_url = os.getenv('RABBITMQ_URL', 'amqp://guest:guest@localhost:5672/')
    exchange_name = os.getenv('VOICE_EVENTS_EXCHANGE', 'voice.events')
    queue_name = os.getenv('VOICE_EVENTS_QUEUE', 'voice.ai.events')
    routing_key = os.getenv('VOICE_EVENTS_ROUTING_KEY', 'voice.intent.detected')

    connection = await aio_pika.connect_robust(rabbitmq_url)
    async with connection:
        channel = await connection.channel()
        exchange = await channel.declare_exchange(exchange_name, aio_pika.ExchangeType.TOPIC, durable=True)
        queue = await channel.declare_queue(queue_name, durable=True)
        await queue.bind(exchange, routing_key=routing_key)
        print(f'[*] Waiting for messages on queue={queue_name}. Press CTRL+C to exit.')
        async with queue.iterator() as queue_iter:
            async for message in queue_iter:
                async with message.process():
                    payload = json.loads(message.body.decode('utf-8'))
                    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    asyncio.run(main())
