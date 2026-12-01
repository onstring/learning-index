"""Show HN stages 4 and 5: category from clef-flash, Chinese blurb from qwen3.

Both label projects whose check verdict is live or review. Failures go to a sibling
errors file and are retried on the next run.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hnlearn import jsonl, ollama, text
from hnlearn.showhn import check, config, github, points, rubric

log = logging.getLogger(__name__)

SHOWN = ("live", "review")
NAME_CHARS = 80
BLURB_CHARS = 200

Labeller = Callable[[dict[str, Any], dict[str, Any], ollama.Transport | None], dict[str, Any]]


def errors_path(out_path: Path) -> Path:
    return out_path.with_suffix(".errors.jsonl")


def shown_projects(candidates_path: Path, points_path: Path,
                   check_path: Path) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """(project, last check row) for every selected project that will be shown."""
    checks = check.latest(check_path)
    return [(p, checks[p["id"]]) for p in points.selected(candidates_path, points_path)
            if p["id"] in checks and checks[p["id"]]["verdict"] in SHOWN]


def classify_one(proj: dict[str, Any], chk: dict[str, Any],
                 transport: ollama.Transport | None) -> dict[str, Any]:
    decision = ollama.systemone(config.CLEF_MODEL, rubric.state_text(proj, chk),
                                rubric.clef_questions(), transport=transport)
    ans = decision.answers["category"]
    choice = ans["choice"]
    return {"category": choice if choice in rubric.CATEGORIES else "other",
            "category_probs": ans.get("probabilities"), "confidence": ans.get("confidence"),
            "model": config.CLEF_MODEL}


def describe_one(proj: dict[str, Any], chk: dict[str, Any],
                 transport: ollama.Transport | None) -> dict[str, Any]:
    reply = ollama.chat_json(config.BLURB_MODEL, rubric.blurb_system(),
                             rubric.state_text(proj, chk), rubric.blurb_schema(),
                             transport=transport)
    return {**clean_reply(reply.data, proj["title"], proj.get("url", "")),
            "model": config.BLURB_MODEL}


def name_supported(name: str, title: str, url: str) -> bool:
    """True when a word of the name (3+ letters) appears in the post title, the URL's host,
    or a GitHub owner/repo.

    Catches a blog-post title taken as the project name ("Creation" for a laptop at
    byran.ee/posts/creation/), so URL paths other than GitHub's do not count.
    """
    nurl = text.normalise_url(url)
    where = github.parse_repo(nurl) or (text.host_of(nurl),)
    hay = re.sub(r"[^a-z0-9]+", " ", f"{title} {' '.join(where)}".lower())
    hay_joined = hay.replace(" ", "")
    words = [w for w in re.split(r"[^a-z0-9]+", name.lower()) if len(w) >= 3]
    return any(f" {w}" in f" {hay}" or w in hay_joined for w in words)


def clean_reply(data: dict[str, Any], title: str, url: str = "") -> dict[str, str]:
    """Validate the blurb model's reply; raise ValueError when unusable."""
    name = str(data.get("name") or "").strip()
    if not name or not name_supported(name, title, url):
        name = rubric.fallback_name(title)
    blurb = str(data.get("blurb") or "").strip()
    if not blurb:
        raise ValueError("empty blurb in reply")
    if not rubric.has_chinese(blurb):
        raise ValueError(f"blurb is not Chinese: {blurb[:80]!r}")
    return {"name": text.truncate(name, NAME_CHARS), "blurb": text.truncate(blurb, BLURB_CHARS)}


def run(labeller: Labeller, candidates_path: Path, points_path: Path, check_path: Path,
        out_path: Path, *, limit: int | None = None,
        transport: ollama.Transport | None = None) -> dict[str, int]:
    """Label shown projects not yet in ``out_path``. Returns counts."""
    # a row counts only for the URL it was made for (missing nurl: older rows, accepted)
    done = {r["id"]: r.get("nurl") for r in jsonl.read(out_path)}
    stats = {"labelled": 0, "failed": 0}
    for proj, chk in shown_projects(candidates_path, points_path, check_path):
        if proj["id"] in done and done[proj["id"]] in (None, proj["nurl"]):
            continue
        if limit is not None and stats["labelled"] + stats["failed"] >= limit:
            break
        t0 = time.monotonic()
        try:
            row = labeller(proj, chk, transport)
        except (ollama.OllamaError, KeyError, TypeError, ValueError) as e:
            stats["failed"] += 1
            jsonl.append(errors_path(out_path), {"id": proj["id"], "error": str(e)[:300]})
            log.warning("label %s failed: %s", proj["id"], e)
            continue
        jsonl.append(out_path, {"id": proj["id"], "nurl": proj["nurl"], **row,
                                "latency": round(time.monotonic() - t0, 2)})
        stats["labelled"] += 1
        if stats["labelled"] % 50 == 0:
            log.info("label: %s", stats)
    return stats
