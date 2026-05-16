from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from . import __version__
from .config import (
    InvisiblePlaywrightUnavailable,
    StealthConfigOptions,
    _coerce_proxy,
    build_playwright_cli_config,
    find_playwright_cli,
    write_json,
)


def _json_arg(value: str | None, *, name: str) -> dict[str, Any] | None:
    if not value:
        return None
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Invalid {name}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise SystemExit(f"Invalid {name}: expected a JSON object")
    return parsed


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="stealth-playwright-cli",
        description="Run Playwright Agent CLI with invisible_playwright's patched stealth Firefox profile.",
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=f"invisible-playwright-cli {__version__}")
    parser.add_argument("--playwright-cli-bin", help="Path to playwright-cli. Defaults to PLAYWRIGHT_CLI_BIN, PATH, then npx playwright-cli.")
    parser.add_argument("--config-out", help="Write generated Playwright CLI config to this path and use it.")
    parser.add_argument("--print-config", action="store_true", help="Print generated config JSON and do not run playwright-cli.")
    parser.add_argument("--dry-run", action="store_true", help="Print the playwright-cli command that would run.")

    stealth = parser.add_argument_group("stealth profile")
    stealth.add_argument("--seed", type=int, help="Deterministic invisible_playwright seed. Omit for random.")
    stealth.add_argument("--pin-json", help="JSON object of invisible_playwright pin values.")
    stealth.add_argument("--extra-prefs-json", help="JSON object of extra Firefox prefs overlaid on generated prefs.")
    stealth.add_argument("--binary-path", help="Override patched Firefox binary path. Defaults to invisible_playwright's cached binary.")
    stealth.add_argument("--proxy", help="Proxy URL. Supports http(s), socks4, socks5. Credentials may be in the URL.")
    stealth.add_argument("--locale", default="en-US", help="Locale passed to invisible_playwright and Playwright context. Default: en-US.")
    stealth.add_argument("--timezone", default="", help="IANA timezone, e.g. Africa/Lagos or America/New_York.")
    stealth.add_argument("--no-humanize", action="store_true", help="Disable invisible_playwright's humanized mouse movement pref.")
    stealth.add_argument("--humanize-max-time", type=float, help="Max seconds for humanized mouse movement. Implies humanize enabled.")
    stealth.add_argument("--firefox-arg", action="append", default=[], help="Extra Firefox launch arg. Repeatable.")
    stealth.add_argument(
        "--headless",
        action="store_true",
        help=(
            "Launch Playwright in true headless mode. Not recommended: invisible_playwright normally "
            "uses headed rendering for fingerprint coherence. Prefer external Xvfb if you need hidden windows."
        ),
    )

    session = parser.add_argument_group("context/session defaults")
    session.add_argument("--persistent-profile", help="Set browser.userDataDir in generated config.")
    session.add_argument("--storage-state", help="Load Playwright storageState JSON.")
    session.add_argument("--ignore-https-errors", action="store_true", help="Set context ignoreHTTPSErrors=true.")
    session.add_argument("--output-dir", help="Set Playwright CLI outputDir.")

    parser.epilog = "Example: stealth-playwright-cli --seed 42 --timezone Africa/Lagos -- open https://example.com --headed"
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args, passthrough = parser.parse_known_args(argv)

    if passthrough and passthrough[0] == "--":
        passthrough = passthrough[1:]
    if not passthrough and not args.print_config:
        parser.error("missing playwright-cli command, e.g. `open https://example.com` or use --print-config")

    humanize: bool | float = True
    if args.no_humanize:
        humanize = False
    if args.humanize_max_time is not None:
        humanize = args.humanize_max_time

    options = StealthConfigOptions(
        seed=args.seed,
        pin=_json_arg(args.pin_json, name="--pin-json"),
        proxy=_coerce_proxy(args.proxy),
        extra_args=args.firefox_arg,
        humanize=humanize,
        locale=args.locale,
        timezone=args.timezone,
        extra_prefs=_json_arg(args.extra_prefs_json, name="--extra-prefs-json"),
        binary_path=args.binary_path,
        headless=args.headless,
        persistent_profile=args.persistent_profile,
        storage_state=args.storage_state,
        ignore_https_errors=args.ignore_https_errors,
        output_dir=args.output_dir,
    )

    try:
        config, env_overrides, seed = build_playwright_cli_config(options)
    except InvisiblePlaywrightUnavailable as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    config.setdefault("metadata", {})["invisiblePlaywrightSeed"] = seed

    if args.print_config:
        print(json.dumps(config, indent=2, sort_keys=True))
        if env_overrides:
            print("\n# Environment overrides:", file=sys.stderr)
            for key, value in env_overrides.items():
                print(f"export {key}={json.dumps(value)}", file=sys.stderr)
        return 0

    if args.config_out:
        config_path = Path(args.config_out).expanduser().resolve()
        write_json(config_path, config)
        temp_dir_ctx = None
    else:
        temp_dir_ctx = tempfile.TemporaryDirectory(prefix="invisible-playwright-cli-")
        config_path = Path(temp_dir_ctx.name) / "playwright-cli.config.json"
        write_json(config_path, config)

    command = [*find_playwright_cli(args.playwright_cli_bin), "--config", str(config_path), *passthrough]
    run_env = os.environ.copy()
    run_env.update(env_overrides)

    if args.dry_run:
        print(" ".join(json.dumps(part) for part in command))
        if env_overrides:
            print("# env:")
            for key, value in env_overrides.items():
                print(f"{key}={json.dumps(value)}")
        if temp_dir_ctx:
            temp_dir_ctx.cleanup()
        return 0

    try:
        completed = subprocess.run(command, env=run_env)
        return completed.returncode
    finally:
        if temp_dir_ctx:
            temp_dir_ctx.cleanup()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
