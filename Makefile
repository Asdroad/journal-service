# make run — всё сразу; make help — список команд.
PY := .venv/bin/python

.PHONY: help setup run web bot test import warm quartiles pace openalex embeddings dist admin users

help:
	@echo "make setup   — окружение и зависимости"
	@echo "make run     — веб-сервис и бот (если есть токен в .env)"
	@echo "make web     — только веб-сервис, http://127.0.0.1:5050"
	@echo "make bot     — только бот"
	@echo "make test    — тесты"
	@echo "make import PDF=перечень.pdf — загрузить новый выпуск перечня ВАК"
	@echo "make warm    — заранее сохранить ответы РЦНИ для показа без сети (CODE=2.3.5 — другая специальность)"
	@echo "make quartiles — собрать уровни и квартили всех журналов перечня (около получаса)"
	@echo "make pace    — сроки публикации и оплата журналов из DOAJ и OpenAlex (около получаса)"
	@echo "make openalex — дособрать статьи журналов из OpenAlex (~900 в день без ключа)"
	@echo "make embeddings — смысловой слой подбора (модель 0,22 ГБ, ~20 минут)"
	@echo "make admin LOGIN=имя — дать роль админа зарегистрированному пользователю"
	@echo "make users   — список пользователей и их роли"
	@echo "make dist    — архив для сдачи в dist/"

$(PY):
	python3 -m venv .venv
	$(PY) -m pip install -q -r requirements-dev.txt

setup: $(PY)

run: $(PY)
	$(PY) run.py

web: $(PY)
	$(PY) manage.py migrate --verbosity 0
	$(PY) manage.py runserver 5050 --noreload

bot: $(PY)
	$(PY) bot.py

test: $(PY)
	$(PY) -m pytest -q

import: $(PY)
	@test -n "$(PDF)" || (echo "Укажите файл: make import PDF=перечень.pdf" && exit 1)
	$(PY) import_vak.py "$(PDF)"

warm: $(PY)
	$(PY) warm_cache.py $(CODE)

quartiles: $(PY)
	$(PY) warm_cache.py --quartiles

pace: $(PY)
	$(PY) collect_pace.py --limit 4000

openalex: $(PY)
	$(PY) enrich_openalex.py --limit 900

embeddings: $(PY)
	$(PY) -m pip install -q -r requirements-semantic.txt
	$(PY) build_embeddings.py

admin: $(PY)
	@test -n "$(LOGIN)" || (echo "Укажите логин: make admin LOGIN=имя" && exit 1)
	$(PY) manage.py users admin "$(LOGIN)"

users: $(PY)
	$(PY) manage.py users list

# Архив собирается из закоммиченного состояния: без .venv, .env и личных данных.
dist:
	@mkdir -p dist
	git archive --format=zip --prefix=journal_service/ -o dist/journal_service.zip HEAD
	@echo "Готово: dist/journal_service.zip"
