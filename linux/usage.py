"""Read subscription usage from the installed Codex and Claude Code clients."""

from __future__ import annotations

import json
import os
import pathlib
import select
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass


@dataclass
class Window:
    used: float | None = None
    resets_at: str | int | None = None


@dataclass
class Usage:
    name: str
    short: Window
    week: Window
    error: str = ""


def _window(value: object, key: str) -> Window:
    if not isinstance(value, dict):
        return Window()
    number = value.get(key)
    try:
        used = max(0.0, min(100.0, float(number))) if number is not None else None
    except (TypeError, ValueError):
        used = None
    return Window(used, value.get("resetsAt", value.get("resets_at")))


def parse_codex(payload: dict) -> Usage:
    limits = payload.get("rateLimitsByLimitId") or {}
    bucket = limits.get("codex") or payload.get("rateLimits") or {}
    return Usage("GPT / Codex", _window(bucket.get("primary"), "usedPercent"),
                 _window(bucket.get("secondary"), "usedPercent"))


def parse_claude(payload: dict) -> Usage:
    return Usage("Claude", _window(payload.get("five_hour"), "utilization"),
                 _window(payload.get("seven_day"), "utilization"))


def codex_usage(timeout: int = 12) -> Usage:
    executable = shutil.which("codex")
    if not executable:
        local = pathlib.Path.home() / ".local" / "bin" / "codex"
        executable = str(local) if local.is_file() else None
    if not executable:
        return Usage("GPT / Codex", Window(), Window(), "Codex CLI nicht gefunden")
    try:
        process = subprocess.Popen(
            [executable, "app-server", "--listen", "stdio://"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, bufsize=1,
        )
    except OSError:
        return Usage("GPT / Codex", Window(), Window(), "Codex CLI nicht gefunden")

    try:
        assert process.stdin and process.stdout
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "clientInfo": {"name": "ai-usage-tray", "version": "1.0"}}},
            {"jsonrpc": "2.0", "method": "initialized", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "account/rateLimits/read", "params": {
                "excludeResetCreditDetails": True}},
        ]
        for message in messages:
            process.stdin.write(json.dumps(message) + "\n")
        process.stdin.flush()
        deadline = time.monotonic() + timeout
        buffer = b""
        while time.monotonic() < deadline:
            ready, _, _ = select.select([process.stdout.fileno()], [], [], max(0, deadline - time.monotonic()))
            if not ready:
                break
            chunk = os.read(process.stdout.fileno(), 65536)
            if not chunk:
                break
            buffer += chunk
            while b"\n" in buffer:
                line, buffer = buffer.split(b"\n", 1)
                try:
                    answer = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if answer.get("id") == 2:
                    if "error" in answer:
                        return Usage("GPT / Codex", Window(), Window(), "Codex: Abfrage fehlgeschlagen")
                    return parse_codex(answer.get("result") or {})
        return Usage("GPT / Codex", Window(), Window(), "Codex: keine Antwort")
    finally:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def claude_cli() -> str | None:
    local = pathlib.Path.home() / ".local/bin/claude"
    return shutil.which("claude") or shutil.which(str(local))


def claude_usage(timeout: int = 10, *, check_session: bool = True) -> Usage:
    config = os.environ.get("CLAUDE_CONFIG_DIR") or pathlib.Path.home() / ".claude"
    credentials = pathlib.Path(config) / ".credentials.json"
    try:
        auth = json.loads(credentials.read_text())["claudeAiOauth"]
        token = auth["accessToken"]
        expires = float(auth.get("expiresAt") or 0) / 1000
        if not isinstance(token, str) or not token:
            raise ValueError
    except (FileNotFoundError, KeyError):
        return Usage("Claude", Window(), Window(), "Bitte bei Claude anmelden")
    except (OSError, TypeError, ValueError):
        return Usage("Claude", Window(), Window(), "Claude-Anmeldedaten nicht lesbar")
    if check_session and expires and expires <= time.time():
        executable = claude_cli()
        if executable:
            try:
                subprocess.run([executable, "auth", "status", "--text"], timeout=timeout,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
            except (OSError, subprocess.TimeoutExpired):
                pass
            return claude_usage(timeout, check_session=False)
    request = urllib.request.Request(
        "https://api.anthropic.com/api/oauth/usage",
        headers={"Authorization": "Bearer " + token,
                 "anthropic-beta": "oauth-2025-04-20",
                 "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return parse_claude(json.load(response))
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            return Usage("Claude", Window(), Window(), "Bitte erneut bei Claude anmelden")
        if exc.code == 429:
            return Usage("Claude", Window(), Window(), "Zu viele Abfragen · bitte warten")
        return Usage("Claude", Window(), Window(), f"Claude: HTTP {exc.code}")
    except (OSError, ValueError):
        return Usage("Claude", Window(), Window(), "Claude: Verbindung fehlgeschlagen")


def _result(future: Future[Usage], name: str) -> Usage:
    try:
        return future.result()
    except Exception:
        # A failed client must not hide the other subscription.
        return Usage(name, Window(), Window(), "Abfrage fehlgeschlagen")


def refresh() -> tuple[Usage, Usage]:
    with ThreadPoolExecutor(max_workers=2) as pool:
        codex = pool.submit(codex_usage)
        claude = pool.submit(claude_usage)
        return _result(codex, "GPT / Codex"), _result(claude, "Claude")


if __name__ == "__main__":
    results = refresh()
    print(json.dumps([{"name": item.name, "short": item.short.__dict__,
                       "week": item.week.__dict__, "error": item.error}
                      for item in results], ensure_ascii=False))
