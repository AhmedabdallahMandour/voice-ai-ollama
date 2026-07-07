.PHONY: setup run up down logs consume health pull-model ollama-list

setup:
	python -m venv .venv
	. .venv/bin/activate && pip install -r requirements.txt
	cp -n .env.example .env || true

run:
	uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

up:
	docker compose up --build

down:
	docker compose down

logs:
	docker compose logs -f voice-ai-service

consume:
	python scripts/consume_events.py

health:
	curl http://localhost:8000/api/health

pull-model:
	docker compose exec ollama ollama pull $${OLLAMA_MODEL:-qwen2.5:1.5b}

ollama-list:
	docker compose exec ollama ollama list
