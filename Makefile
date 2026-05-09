.PHONY: up down logs ps test frontend-test simulate

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f backend

ps:
	docker compose ps

test:
	pytest

frontend-test:
	cd frontend && npm test -- --watchAll=false

simulate:
	curl -s -X POST localhost:8000/api/simulate/api-failure
