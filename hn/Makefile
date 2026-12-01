# Pipeline orchestration. Every stage resumes from its output file, so `make all` is safe
# to re-run after an interruption. clef-flash is unloaded before the describe stage because
# the two Ollama models do not fit in memory together on a 32 GB machine.

PY := uv run python -I -m hnlearn
# The site is published from the repo root's site/ folder, beside the Reddit section.
OUT ?= ../site/hn

.PHONY: all build_db candidates fetch classify describe assemble site test lint clean-site

all: build_db candidates fetch classify describe assemble site

build_db:
	$(PY) build_db -v

candidates:
	$(PY) candidates

fetch:
	$(PY) fetch -v

classify:
	$(PY) classify -v

describe:
	-ollama stop clef-flash
	$(PY) describe -v
	-ollama stop qwen3:30b-a3b

assemble:
	$(PY) assemble

site:
	$(PY) site --out $(OUT)

# ---- Show HN section (data in data/showhn/, page in ../site/showhn/) ----
# Needs build_db. LIMIT=N runs a pilot on the first N rows of each stage.
# GITHUB_TOKEN (optional) switches repo checks to the GitHub API, which adds stars and
# homepages reliably; without it the public repo pages are read.
SHOWHN_OUT ?= ../site/showhn
# The check stage takes GITHUB_TOKEN from the environment, else from the gh CLI login,
# and passes it to that one command only; it is never written to disk.
GH_TOKEN_ENV = GITHUB_TOKEN="$${GITHUB_TOKEN:-$$(gh auth token 2>/dev/null)}"
LIMIT ?=
LIMIT_ARG = $(if $(LIMIT),--limit $(LIMIT))

.PHONY: showhn showhn-candidates showhn-points showhn-check showhn-recheck showhn-classify \
        showhn-describe showhn-assemble showhn-site

showhn: showhn-candidates showhn-points showhn-check showhn-classify showhn-describe \
        showhn-assemble showhn-site

showhn-candidates:
	$(PY) showhn-candidates

showhn-points:
	$(PY) showhn-points -v $(LIMIT_ARG)

showhn-check:
	@$(GH_TOKEN_ENV) $(PY) showhn-check -v $(LIMIT_ARG)

# re-test every project, for example before republishing
showhn-recheck:
	@$(GH_TOKEN_ENV) $(PY) showhn-check -v --recheck $(LIMIT_ARG)

showhn-classify:
	$(PY) showhn-classify -v $(LIMIT_ARG)

showhn-describe:
	-ollama stop clef-flash
	$(PY) showhn-describe -v $(LIMIT_ARG)
	-ollama stop qwen3:30b-a3b

showhn-assemble:
	$(PY) showhn-assemble

showhn-site:
	$(PY) showhn-site --out $(SHOWHN_OUT)

test:
	uv run pytest --cov

lint:
	uv run ruff check src tests

clean-site:
	rm -rf $(OUT)
