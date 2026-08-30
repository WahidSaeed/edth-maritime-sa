"""Featherless.ai — prose for the evidence card, and nothing else.

The one place a language model touches this system, and the boundary is drawn
tightly on purpose:

* It is handed the **already-computed** card — verdict, action, probability,
  every ledger term with its decibels, the rationale lines. It writes those up
  as a brief a duty officer can read.
* It may not add a fact, name a hull the ledger does not, or restate the
  verdict as anything other than what was computed. The prompt says so, and the
  card it is summarising is printed verbatim underneath it in the same PDF, so
  a drift is visible on the page rather than hidden by it.
* It is never in a decision path. Gap classification, the jam/spoof
  discriminator, identity validation and prioritisation are arithmetic, and
  stay arithmetic.

No key, no network, or a refusal from the API is not an error: the caller falls
back to a deterministic template. A card that reaches the operator without
prose is fine; one that waits on a third party is not.
"""

from __future__ import annotations

import json
import os
from typing import Any

from .base import SourceUnavailable, USER_AGENT

SOURCE = "featherless"
URL = "https://api.featherless.ai/v1/chat/completions"

# Ungated instruct model. Much of the Featherless catalogue is gated behind a
# HuggingFace OAuth link and answers 403 `model_gated_needs_oauth`, which is a
# configuration failure that looks like an outage; this one serves on the key
# alone. Override with FEATHERLESS_MODEL.
DEFAULT_MODEL = "Qwen/Qwen2.5-7B-Instruct"

SYSTEM = (
    "You write the summary paragraph at the top of a maritime watch officer's "
    "evidence card. You are given a verdict that has ALREADY been computed by a "
    "deterministic rule-based system.\n"
    "Rules, all absolute:\n"
    "- Never introduce a fact, vessel, place or number that is not in the input.\n"
    "- Never change, soften or strengthen the verdict or the recommended action.\n"
    "- Never speculate about intent, motive or nationality.\n"
    "- Quote the probability and decibel figures exactly as given.\n"
    "- If the system recommended no action or exculpated the contact, say so "
    "plainly; that restraint is the finding, not an absence of one.\n"
    "Write 3-5 sentences of plain professional prose. No headings, no bullet "
    "points, no markdown, no preamble such as 'Here is'. Begin with the vessel."
)


def model() -> str:
    return (os.environ.get("FEATHERLESS_MODEL") or "").strip() or DEFAULT_MODEL


def available() -> bool:
    return bool((os.environ.get("FEATHERLESS_API_KEY") or "").strip())


def summarise(digest: dict[str, Any], *, timeout: float = 45.0) -> str:
    """Prose for one card. Raises :class:`SourceUnavailable` on any refusal."""

    key = (os.environ.get("FEATHERLESS_API_KEY") or "").strip()
    if not key:
        raise SourceUnavailable(SOURCE, "no API key -- set FEATHERLESS_API_KEY")

    try:
        import httpx
    except ImportError as exc:  # pragma: no cover - depends on install extra
        raise SourceUnavailable(SOURCE, "httpx not installed") from exc

    body = {
        "model": model(),
        # Deterministic: the same card must export the same document, or two
        # people holding copies cannot check them against each other.
        "temperature": 0,
        "max_tokens": 400,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps(digest, indent=1, default=str)},
        ],
    }
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(
                URL, json=body,
                headers={"Authorization": f"Bearer {key}",
                         "Content-Type": "application/json",
                         "User-Agent": USER_AGENT},
            )
    except Exception as exc:
        raise SourceUnavailable(SOURCE, f"network error: {type(exc).__name__}: {exc}") from exc

    if resp.status_code in (401, 403):
        detail = ""
        try:
            detail = resp.json().get("error", {}).get("code", "")
        except Exception:
            pass
        raise SourceUnavailable(SOURCE, f"HTTP {resp.status_code}: {detail or 'not authorised'}")
    if resp.status_code >= 400:
        raise SourceUnavailable(SOURCE, f"HTTP {resp.status_code}: {resp.text[:160]}")

    try:
        text = resp.json()["choices"][0]["message"]["content"]
    except Exception as exc:
        raise SourceUnavailable(SOURCE, f"unparseable response: {exc}") from exc

    text = (text or "").strip()
    if not text:
        raise SourceUnavailable(SOURCE, "empty completion")
    return text
