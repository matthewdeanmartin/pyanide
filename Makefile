.PHONY: check
check: lint test

.PHONY: lint
lint:
	uv run ruff check .
	uv run black --check .
	uv run mypy pyanide --platform win32
	uv run mypy pyanide --platform linux
	uv run mypy pyanide --platform darwin

.PHONY: format
format:
	uv run ruff check . --fix
	uv run black .

# These start and stop real processes, with names that nothing else has.
.PHONY: test
test:
	uv run pytest --cov --cov-fail-under 80

# Retake the picture of the window in the README and on the website
.PHONY: screenshot
screenshot:
	uv run --with pillow python scripts/screenshot.py

.PHONY: build
build:
	rm -rf dist
	uv build --no-sources
	uvx twine==7.0.0 check --strict dist/*

.PHONY: clean
clean:
	rm -rf dist htmlcov .coverage .mypy_cache .pytest_cache .ruff_cache

# ── Dogfooding targets (independent, not wired into check) ───────────────────

.PHONY: changelog-check
changelog-check:
	uv run kaclm validate

.PHONY: version-check
version-check:
	@uv run jiggle_version check

.PHONY: dev-status
dev-status:
	@uv run troml-dev-status validate .

.PHONY: prerelease-check
prerelease-check: version-check dev-status changelog-check
	@echo "Pre-release checks passed."

.PHONY: dont-be-lazy
dont-be-lazy:
	@uv run dont_be_lazy --root . --no-color summary
	@uv run dont_be_lazy --root . --no-color scan pyanide --no-config-suppressions || true

.PHONY: pydoc-docs
pydoc-docs:
	@uv run pydoc_fork pyanide -o ./pydoc/
