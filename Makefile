help:
	cat Makefile

################################################################################

ci:
	uv sync
	make format
	make lint
	make type-check
	make test

lint:
	uv run ruff check --fix .
	uv run lint-imports

format:
	uv run ruff format .

setup:
	@if [ -f bootstrap.py ]; then uv run python bootstrap.py; fi
	uv sync
	uv run pre-commit install --install-hooks
	uv tool install --editable .
	uv run mitate setup

test:
	uv run pytest --cov

type-check:
	uv run ty check tests

dist:
	rm -rf dist
	uv build --wheel
	cd "$$(mktemp -d)" && uv run --isolated --no-project --with $(CURDIR)/dist/*.whl \
		python -c "import pathlib, mitate.web.app as app; origin = pathlib.Path(app.__file__); assert 'site-packages' in origin.parts, origin; assert (origin.parent / 'static' / 'index.html').is_file(), 'The page is missing from the wheel.'"

################################################################################

.PHONY: \
	dist \
	ci \
	format \
	help \
	lint \
	setup \
	test \
	type-check
