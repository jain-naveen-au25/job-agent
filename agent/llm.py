"""Calls Claude through the Claude Code CLI (`claude -p`), so it runs on your
Claude subscription instead of a paid API key."""
from __future__ import annotations

import json
import re
import shutil
import subprocess


class LLMError(RuntimeError):
    pass


def ask(prompt: str, model: str | None = None, timeout: int = 300, effort: str | None = None) -> str:
    exe = shutil.which("claude")
    if not exe:
        raise LLMError("The `claude` CLI was not found on PATH. Install Claude Code and run `claude` once to log in.")
    # Plain text-in/text-out: no tools, no MCP servers to start, nothing saved as a session.
    cmd = [exe, "-p", "--output-format", "json", "--tools", "", "--strict-mcp-config",
           "--no-session-persistence"]
    if model:
        cmd += ["--model", model]
    if effort:
        cmd += ["--effort", effort]
    try:
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise LLMError(f"claude took longer than {timeout}s and was stopped")
    if proc.returncode != 0:
        raise LLMError(f"claude exited {proc.returncode}: {proc.stderr.strip()[:500]}")
    try:
        envelope = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return proc.stdout
    if envelope.get("is_error"):
        raise LLMError(f"claude returned an error: {envelope.get('result')}")
    return envelope.get("result", "")


def extract_json(text: str):
    """Pull the first JSON object or array out of a model reply."""
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1)
    for opener, closer in (("{", "}"), ("[", "]")):
        start = text.find(opener)
        end = text.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                continue
    raise LLMError(f"No JSON found in model reply: {text[:300]}")


def ask_json(prompt: str, model: str | None = None, retries: int = 1, effort: str | None = None):
    last = None
    for _ in range(retries + 1):
        reply = ask(prompt + "\n\nRespond with JSON only, no commentary.", model=model, effort=effort)
        try:
            return extract_json(reply)
        except LLMError as e:
            last = e
    raise last
