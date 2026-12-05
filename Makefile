.PHONY: up env test test-ui down

up: env
	docker compose build api web
	docker compose up --wait --no-build web worker
	@echo "Кабинет доступен на http://$$(docker compose port web 3000)/accounts"

env:
	@python3 scripts/local_env.py

test: env
	docker compose --profile test run --build --rm tests

test-ui: env
	docker compose build api web
	sh scripts/test_ui.sh

down: env
	docker compose --profile test down
