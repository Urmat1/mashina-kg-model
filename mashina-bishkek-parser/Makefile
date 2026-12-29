## mashina.kg — scraper & dataset builder
##
## Run `make help` for the command list.

SHELL := /bin/bash
.DEFAULT_GOAL := help

VENV    := venv
PY      := $(VENV)/bin/python

# Which run config. CONFIG=<path> overrides it.
VERTICAL ?= bishkek
CONFIG  ?= configs/$(VERTICAL).yaml
LIMIT   ?=
# `make categories` inputs
OUT     ?= configs/categories/mashina.yaml
FORCE   ?=

# -- colours ----------------------------------------------------------------
BOLD   := \033[1m
DIM    := \033[2m
RESET  := \033[0m
CYAN   := \033[36m
GREEN  := \033[32m
YELLOW := \033[33m
BLUE   := \033[34m
RED    := \033[31m

define banner
	@printf "$(BOLD)$(CYAN)\n"
	@printf "  ┌─────────────────────────────────────────────┐\n"
	@printf "  │  mashina.kg  ·  %-28s│\n" "$(1)"
	@printf "  └─────────────────────────────────────────────┘\n"
	@printf "$(RESET)\n"
endef

.PHONY: help setup login probe parsing_run make_hf_dataset validate categories clean lint test

help: ## Show this help
	$(call banner,command reference)
	@printf "$(BOLD)Usage:$(RESET) make $(CYAN)<target>$(RESET) [$(DIM)VAR=value$(RESET)]\n\n"
	@printf "$(BOLD)Targets:$(RESET)\n"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| sort \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  $(CYAN)%-18s$(RESET) %s\n", $$1, $$2}'
	@printf "\n$(BOLD)Variables:$(RESET)\n"
	@printf "  $(YELLOW)%-18s$(RESET) %s\n" "VERTICAL" "which configs/<name>.yaml to run (default: all)"
	@printf "  $(YELLOW)%-18s$(RESET) %s\n" "CONFIG" "explicit config path (overrides VERTICAL)"
	@printf "  $(YELLOW)%-18s$(RESET) %s\n" "LIMIT"  "stop after N listings (e.g. make parsing_run LIMIT=200)"
	@printf "\n$(BOLD)Run configs:$(RESET)\n"
	@for f in configs/*.yaml; do \
		printf "  $(GREEN)%-18s$(RESET) %s\n" "$$(basename $$f .yaml)" "$$f"; done
	@printf "\n$(BOLD)Typical flow:$(RESET)\n"
	@printf "  $(DIM)1.$(RESET) make $(GREEN)setup$(RESET)             $(DIM)# venv + deps$(RESET)\n"
	@printf "  $(DIM)2.$(RESET) make $(GREEN)probe$(RESET)             $(DIM)# API reachable? ads per category$(RESET)\n"
	@printf "  $(DIM)3.$(RESET) make $(GREEN)parsing_run$(RESET) $(YELLOW)LIMIT=200$(RESET) $(DIM)# a small test crawl$(RESET)\n"
	@printf "  $(DIM)4.$(RESET) make $(GREEN)parsing_run$(RESET)       $(DIM)# the full crawl (resumable — safe to re-run)$(RESET)\n"
	@printf "     $(DIM)…or:$(RESET) make $(GREEN)parsing_run$(RESET) $(YELLOW)VERTICAL=cars$(RESET) $(DIM)# passenger cars only$(RESET)\n"
	@printf "  $(DIM)5.$(RESET) make $(GREEN)validate$(RESET)          $(DIM)# keys, FKs, images, coverage$(RESET)\n"
	@printf "  $(DIM)6.$(RESET) make $(GREEN)make_hf_dataset$(RESET)   $(DIM)# parquet subsets + card (+ private push)$(RESET)\n\n"

setup: ## Create the virtualenv (uv) and install dependencies
	$(call banner,setup)
	@command -v uv >/dev/null 2>&1 || { \
		printf "$(YELLOW)uv not found — installing…$(RESET)\n"; \
		curl -LsSf https://astral.sh/uv/install.sh | sh; }
	@if [ -x "$(PY)" ]; then \
		printf "$(BLUE)▸ reusing virtualenv$(RESET) $(DIM)$(VENV)$(RESET)\n"; \
	else \
		printf "$(BLUE)▸ creating virtualenv$(RESET) $(DIM)$(VENV)$(RESET)\n"; \
		uv venv $(VENV); fi
	@printf "$(BLUE)▸ installing dependencies$(RESET)\n"
	@VIRTUAL_ENV=$(VENV) uv pip install -e ".[dev]"
	@printf "\n$(GREEN)$(BOLD)✓ ready$(RESET) — next: $(CYAN)make probe$(RESET)\n\n"

login: ## Authenticate with HuggingFace (hf auth login) — only needed to push
	$(call banner,huggingface login)
	@printf "$(DIM)A token with write access is needed only to push the (private) dataset.$(RESET)\n\n"
	@$(VENV)/bin/hf auth login
	@printf "\n$(GREEN)$(BOLD)✓ logged in$(RESET)\n\n"

probe: ## Check the API and count ads per in-scope category
	$(call banner,probe api)
	@$(PY) -m mashina_parser.cli --config $(CONFIG) probe

parsing_run: ## Scrape mashina.kg (resumable; VERTICAL=cars, LIMIT=N for a smaller run)
	$(call banner,parsing run)
	@printf "$(DIM)config: $(CONFIG)$(RESET)\n"
	@printf "$(DIM)Interrupt safely with Ctrl-C — re-running resumes where it stopped.$(RESET)\n\n"
	@$(PY) -m mashina_parser.cli --config $(CONFIG) crawl $(if $(LIMIT),--limit $(LIMIT))
	@printf "\n$(GREEN)$(BOLD)✓ crawl finished$(RESET) — next: $(CYAN)make validate$(RESET)\n\n"

validate: ## Check primary keys, foreign keys and images; report coverage
	$(call banner,validate)
	@$(PY) -m mashina_parser.cli --config $(CONFIG) validate

make_hf_dataset: ## Build the HuggingFace dataset (and push privately if configured)
	$(call banner,build hf dataset)
	@$(PY) -m mashina_parser.cli --config $(CONFIG) build
	@printf "\n$(GREEN)$(BOLD)✓ dataset built$(RESET)\n\n"

categories: ## Regenerate / refresh the taxonomy from the live tree (OUT=<path> FORCE=1)
	$(call banner,generate taxonomy)
	@$(PY) -m mashina_parser.cli --config $(CONFIG) categories --out $(OUT) $(if $(FORCE),--force)
	@printf "\n$(GREEN)$(BOLD)✓ written$(RESET) $(OUT) $(DIM)— review section/deal/flags, then diff$(RESET)\n\n"

lint: ## Run ruff and mypy
	@$(VENV)/bin/ruff check mashina_parser tests
	@$(VENV)/bin/mypy mashina_parser || true

test: ## Run the test suite (offline — synthetic fixtures)
	@$(VENV)/bin/pytest -q

clean: ## Remove scraped data, logs and built datasets (keeps the venv)
	$(call banner,clean)
	@printf "$(RED)removing:$(RESET) data*/ hf_dataset*/ logs/\n"
	@rm -rf data data_* hf_dataset hf_dataset_* logs
	@find . -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true
	@printf "$(GREEN)✓ clean$(RESET)\n\n"
