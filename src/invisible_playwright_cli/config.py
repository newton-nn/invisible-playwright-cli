from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


class InvisiblePlaywrightUnavailable(RuntimeError):
    pass


@dataclass
class StealthConfigOptions:
    seed: int | None = None
    pin: dict[str, Any] | None = None
    proxy: dict[str, str] | None = None
    extra_args: list[str] = field(default_factory=list)
    humanize: bool | float = True
    locale: str = "en-US"
    timezone: str = ""
    extra_prefs: dict[str, Any] | None = None
    binary_path: str | None = None
    headless: bool = False
    persistent_profile: str | None = None
    storage_state: str | None = None
    ignore_https_errors: bool = False
    output_dir: str | None = None


def _import_invisible():
    try:
        from invisible_playwright.launcher import InvisiblePlaywright  # type: ignore
        from invisible_playwright._proxy import configure_proxy  # type: ignore
    except Exception as exc:  # pragma: no cover - depends on optional external package
        raise InvisiblePlaywrightUnavailable(
            "invisible_playwright is not installed or could not be imported. "
            "Install it with: pip install invisible-playwright"
        ) from exc
    return InvisiblePlaywright, configure_proxy


def _coerce_proxy(proxy_url: str | None) -> dict[str, str] | None:
    if not proxy_url:
        return None
    parsed = urlparse(proxy_url)
    if not parsed.scheme or not parsed.hostname:
        return {"server": proxy_url}
    server = f"{parsed.scheme}://{parsed.hostname}"
    if parsed.port:
        server += f":{parsed.port}"
    proxy: dict[str, str] = {"server": server}
    if parsed.username:
        proxy["username"] = parsed.username
    if parsed.password:
        proxy["password"] = parsed.password
    return proxy


def _js_context_key(key: str) -> str:
    # Python Playwright uses snake_case; Node Playwright expects camelCase.
    mapping = {
        "device_scale_factor": "deviceScaleFactor",
        "color_scheme": "colorScheme",
        "timezone_id": "timezoneId",
        "ignore_https_errors": "ignoreHTTPSErrors",
        "storage_state": "storageState",
        "user_agent": "userAgent",
        "base_url": "baseURL",
        "record_video_dir": "recordVideoDir",
        "record_video_size": "recordVideoSize",
        "http_credentials": "httpCredentials",
    }
    return mapping.get(key, key)


def _to_node_context_options(py_options: dict[str, Any]) -> dict[str, Any]:
    return {_js_context_key(k): v for k, v in py_options.items()}


def build_playwright_cli_config(options: StealthConfigOptions) -> tuple[dict[str, Any], dict[str, str], int]:
    """Build a Playwright Agent CLI config using invisible_playwright internals.

    Returns (config_json, env_overrides, seed).
    """
    InvisiblePlaywright, configure_proxy = _import_invisible()

    invisible = InvisiblePlaywright(
        seed=options.seed,
        pin=options.pin,
        # Important: don't ask InvisiblePlaywright to create a virtual display here.
        # Playwright CLI's daemon may outlive this wrapper process, so we cannot
        # safely own Xvfb lifecycle from a one-shot wrapper.
        headless=False,
        proxy=options.proxy,
        extra_args=options.extra_args,
        humanize=options.humanize,
        locale=options.locale,
        timezone=options.timezone,
        extra_prefs=options.extra_prefs,
        binary_path=options.binary_path,
    )

    # Use the package's own private helpers deliberately: they encode the core
    # stealth profile contract (prefs, coherent viewport/screen/DPR, TZ env).
    executable = str(options.binary_path or __import__("invisible_playwright.download", fromlist=["ensure_binary"]).ensure_binary())
    prefs = invisible._build_prefs()  # noqa: SLF001 - intentional integration boundary
    playwright_proxy = configure_proxy(options.proxy, prefs)
    env = invisible._build_env()  # noqa: SLF001
    context_options = _to_node_context_options(invisible._default_context_kwargs())  # noqa: SLF001

    if options.storage_state:
        context_options["storageState"] = options.storage_state
    if options.ignore_https_errors:
        context_options["ignoreHTTPSErrors"] = True

    launch_options: dict[str, Any] = {
        "executablePath": executable,
        # invisible_playwright keeps Firefox in headed mode for fingerprint coherence.
        # If users truly need hidden execution, run under an external Xvfb service.
        "headless": bool(options.headless),
        "firefoxUserPrefs": prefs,
        "args": options.extra_args,
    }
    if playwright_proxy:
        launch_options["proxy"] = playwright_proxy

    browser_config: dict[str, Any] = {
        "browserName": "firefox",
        "launchOptions": launch_options,
        "contextOptions": context_options,
    }
    if options.persistent_profile:
        browser_config["userDataDir"] = options.persistent_profile

    config: dict[str, Any] = {
        "browser": browser_config,
        "snapshot": {"mode": "full"},
    }
    if options.output_dir:
        config["outputDir"] = options.output_dir

    env_overrides = {
        k: v for k, v in env.items()
        if os.environ.get(k) != v and k in {"TZ", "STEALTHFOX_WEBRTC_PUBLIC_IP"}
    }
    return config, env_overrides, invisible.seed


def find_playwright_cli(explicit: str | None = None) -> list[str]:
    if explicit:
        return [explicit]
    env_bin = os.environ.get("PLAYWRIGHT_CLI_BIN")
    if env_bin:
        return [env_bin]
    for candidate in ("playwright-cli",):
        found = shutil.which(candidate)
        if found:
            return [found]
    npx = shutil.which("npx")
    if npx:
        return [npx, "playwright-cli"]
    raise FileNotFoundError(
        "Could not find playwright-cli. Install it with `npm install -g @playwright/cli` "
        "or set PLAYWRIGHT_CLI_BIN=/path/to/playwright-cli."
    )


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
