.PHONY: sync fetch run config help

help:
	@echo "uv sync                         Install project dependencies into .venv"
	@echo "uv run stealth-playwright-cli    Run the wrapper"
	@echo "make fetch                       Download invisible_playwright patched Firefox"
	@echo "make config                      Print a sample generated config"

sync:
	uv sync

fetch:
	uv run python -m invisible_playwright fetch

config:
	uv run stealth-playwright-cli --seed 42 --timezone Africa/Lagos --print-config

run:
	uv run stealth-playwright-cli -- open about:blank --headed
