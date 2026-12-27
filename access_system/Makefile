# make run — запустить сайт; make help — список команд. Без make: python run.py
PY := .venv/bin/python

.PHONY: help run test admin users

help:
	@echo "make run              — сайт на http://127.0.0.1:5050"
	@echo "make test             — тесты"
	@echo "make admin LOGIN=имя  — дать роль админа зарегистрированному пользователю"
	@echo "make users            — список пользователей и их роли"

$(PY):
	python3 -m venv .venv
	$(PY) -m pip install -q -r requirements.txt

run: $(PY)
	$(PY) run.py

test: $(PY)
	$(PY) -m pytest -q

admin: $(PY)
	@test -n "$(LOGIN)" || (echo "Укажите логин: make admin LOGIN=имя" && exit 1)
	$(PY) run.py admin "$(LOGIN)"

users: $(PY)
	$(PY) run.py list
