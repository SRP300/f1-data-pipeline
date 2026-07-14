"""
Discord delivery layer for the story engine.

Turns the assembled recap into a Discord rich embed and posts it to an incoming
webhook.  Everything here is opt-in (see ``--post`` in ``__main__``); the engine
still prints to stdout by default.

Secret handling: the webhook URL is a secret and is NEVER committed.  It is read
from the ``DISCORD_WEBHOOK_URL`` environment variable, or from a local ``.env``
file at the project root (a tiny KEY=VALUE parser lives here — no python-dotenv
dependency).  ``.env`` is gitignored.

Only third-party dependency used is ``requests`` (already in requirements.txt).
"""

import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path

import requests

logger = logging.getLogger(__name__)

# Project root is one level up from this file's directory (matches extractor).
PROJECT_ROOT = Path(__file__).resolve().parent.parent

ENV_VAR = "DISCORD_WEBHOOK_URL"

# Discord embed limits (https://discord.com/developers/docs/resources/channel).
MAX_TITLE = 256
MAX_DESCRIPTION = 4096
MAX_FIELD_VALUE = 1024
MAX_FIELDS = 25
MAX_TOTAL = 6000

# F1 red — a tasteful accent for the embed's left border.
F1_RED = 0xE10600

# Bullet prefix for story lines in the embed description.  Kept as a literal
# bullet (not markdown "- ") so rendering doesn't depend on Discord's list
# handling; each story sits on its own "\n"-separated line.
_STORY_BULLET = "• "

# Network timeout for the webhook POST (seconds).
REQUEST_TIMEOUT = 15
# Cap how long we honour a 429 Retry-After so we never hang.
MAX_RETRY_WAIT = 30.0


# ---------------------------------------------------------------------------
# Secret loading
# ---------------------------------------------------------------------------

def _parse_env_file(path: Path) -> dict[str, str]:
    """Parse a simple ``KEY=VALUE`` .env file into a dict.

    Blank lines and ``#`` comments are skipped, an optional ``export`` prefix is
    stripped, and surrounding single/double quotes on the value are removed.
    Deliberately minimal — we do not want a python-dotenv dependency.
    """
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


def load_webhook_url() -> str | None:
    """Return the Discord webhook URL, or ``None`` if it is not configured.

    Checks the ``DISCORD_WEBHOOK_URL`` environment variable first, then a
    ``.env`` file at the project root.  Never raises — callers decide how to
    handle a missing secret.
    """
    url = os.environ.get(ENV_VAR)
    if url and url.strip():
        return url.strip()

    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        value = _parse_env_file(env_path).get(ENV_VAR)
        if value:
            return value.strip()

    return None


# ---------------------------------------------------------------------------
# Embed construction (with a pre-send validator)
# ---------------------------------------------------------------------------

@dataclass
class RecapParts:
    """The recap as structured pieces, so the embed can place them properly.

    Attributes:
        header: The race header line, e.g. "🏁 Chinese Grand Prix, Round 2".
        podium: The podium medals line, e.g. "🥇 A 🥈 B 🥉 C".
        stories: The ranked, fired story lines (one string each).
        standings: The championship snapshot, e.g. "Championship: 1. ...".
    """

    header: str
    podium: str
    stories: list[str]
    standings: str


def parts_from_recap(
    podium_block: str, stories: list[str], standings: str
) -> RecapParts:
    """Split the recap's existing strings into structured :class:`RecapParts`.

    ``get_podium`` returns a two-line "header\\nmedals" block; we split it here
    so the embed can use the header as its title and the medals as content.  No
    existing module/furniture behaviour is changed.
    """
    header, _, medals = podium_block.partition("\n")
    return RecapParts(
        header=header.strip(),
        podium=medals.strip(),
        stories=list(stories),
        standings=standings.strip(),
    )


def _fit_description(
    podium: str, stories: list[str], budget: int
) -> tuple[str, bool]:
    """Assemble the description (podium + story lines) within *budget* chars.

    Drops trailing story lines (noting "(+N more)") until it fits, then hard-
    clamps as a last resort.  Returns ``(description, truncated)``.
    """
    stories = [line for line in stories if line]

    def render(kept: list[str], hidden: int) -> str:
        # Blocks are separated by a blank line ("\n\n"); lines within a block by
        # "\n".  The podium sits on its own line, then each story gets its own
        # bulleted line so Discord renders them separately (descriptions honour
        # "\n" for line breaks).
        blocks: list[str] = []
        if podium:
            blocks.append(podium)
        story_lines = [f"{_STORY_BULLET}{line}" for line in kept]
        if hidden > 0:
            story_lines.append(f"(+{hidden} more)")
        if story_lines:
            blocks.append("\n".join(story_lines))
        return "\n\n".join(blocks)

    kept = list(stories)
    description = render(kept, 0)
    truncated = False

    while len(description) > budget and kept:
        kept.pop()
        truncated = True
        description = render(kept, len(stories) - len(kept))

    if len(description) > budget:
        # Even the podium (or the note) alone exceeds the budget — clamp hard.
        description = description[:budget]
        truncated = True

    return description, truncated


def build_embed(parts: RecapParts) -> dict:
    """Build a Discord embed dict from the recap parts.

    Includes a PRE-SEND VALIDATOR: the result is guaranteed to respect Discord's
    limits (title <= 256, description <= 4096, field value <= 1024, <= 25 fields,
    total <= 6000).  Over-long recaps are truncated gracefully (story lines are
    trimmed) rather than being rejected by Discord; a warning is logged.
    """
    title = (parts.header or "F1 Race Recap").strip()[:MAX_TITLE]

    fields: list[dict] = []
    standings = parts.standings.strip()
    if standings:
        # Drop the redundant "Championship: " prefix — the field name says it.
        prefix = "Championship: "
        value = standings[len(prefix):] if standings.startswith(prefix) else standings
        fields.append(
            {"name": "Championship", "value": value[:MAX_FIELD_VALUE], "inline": False}
        )
    fields = fields[:MAX_FIELDS]

    # Reserve room for everything else so the whole embed stays <= MAX_TOTAL.
    overhead = len(title) + sum(len(f["name"]) + len(f["value"]) for f in fields)
    desc_budget = max(0, min(MAX_DESCRIPTION, MAX_TOTAL - overhead))

    description, truncated = _fit_description(
        parts.podium.strip(), parts.stories, desc_budget
    )
    if truncated:
        logger.warning(
            "Recap embed exceeded Discord limits; truncated story lines to fit."
        )

    embed: dict = {"title": title, "color": F1_RED, "description": description}
    if fields:
        embed["fields"] = fields
    return embed


# ---------------------------------------------------------------------------
# Delivery
# ---------------------------------------------------------------------------

def _retry_after_seconds(resp: requests.Response) -> float:
    """Extract a 429 Retry-After wait (seconds), capped, defaulting to 1s."""
    header = resp.headers.get("Retry-After")
    if header:
        try:
            return min(float(header), MAX_RETRY_WAIT)
        except (TypeError, ValueError):
            pass
    try:
        return min(float(resp.json().get("retry_after", 1.0)), MAX_RETRY_WAIT)
    except Exception:
        return 1.0


def post_recap(webhook_url: str, embed: dict) -> bool:
    """POST the embed to the Discord webhook. Return True on success.

    Discord returns 204 No Content on success.  A 429 (rate limited) is honoured
    once via Retry-After; any other status (or a network error) is logged and
    returns False — this never raises so a failed post can't crash a cron run.
    """
    payload = {"embeds": [embed]}

    try:
        resp = requests.post(webhook_url, json=payload, timeout=REQUEST_TIMEOUT)
    except requests.RequestException as exc:
        logger.error("Could not reach Discord webhook: %s", exc)
        return False

    if resp.status_code == 204:
        return True

    if resp.status_code == 429:
        wait = _retry_after_seconds(resp)
        logger.warning("Discord rate-limited (429); retrying once in %.1fs.", wait)
        time.sleep(wait)
        try:
            retry = requests.post(webhook_url, json=payload, timeout=REQUEST_TIMEOUT)
        except requests.RequestException as exc:
            logger.error("Discord retry could not reach webhook: %s", exc)
            return False
        if retry.status_code == 204:
            return True
        logger.error(
            "Discord post failed after retry: %s %s",
            retry.status_code, retry.text[:500],
        )
        return False

    logger.error("Discord post failed: %s %s", resp.status_code, resp.text[:500])
    return False
