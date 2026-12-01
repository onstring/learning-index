"""Show HN stage 2: refetch each candidate's current points from the HN Firebase API.

The dataset's scores are stale in some months; the API has the real ones. Rows with an
error are retried on the next run. ``selected`` applies the points cut and dedupes.
"""

from __future__ import annotations

import http.client
import json
import logging
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from hnlearn import config as base
from hnlearn import jsonl
from hnlearn.showhn import config

log = logging.getLogger(__name__)

Getter = Callable[[str, float], Any]
MAX_BYTES = 1_000_000


def get_json(url: str, timeout: float) -> Any:
    """GET a fixed-host JSON API and parse it."""
    req = urllib.request.Request(url, headers={"User-Agent": base.FETCH_USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed API host
        return json.loads(resp.read(MAX_BYTES))


def fetch_item(item_id: int, *, get: Getter | None = None,
               timeout: float = config.POINTS_TIMEOUT_S) -> dict[str, Any]:
    """Current score and flags for one item. Never raises; failures go in ``error``."""
    row: dict[str, Any] = {"id": item_id, "score": None, "descendants": None, "dead": False,
                           "deleted": False, "error": None,
                           "fetched_at": datetime.now(UTC).isoformat(timespec="seconds")}
    try:
        item = (get or get_json)(config.HN_ITEM_API.format(id=item_id), timeout)
    except (OSError, ValueError, http.client.HTTPException) as e:  # URLError is an OSError
        return {**row, "error": f"{type(e).__name__}: {str(e)[:120]}"}
    if not isinstance(item, dict):  # null: the item no longer exists
        return {**row, "deleted": True}
    return {**row, "score": item.get("score"), "descendants": item.get("descendants"),
            "dead": bool(item.get("dead")), "deleted": bool(item.get("deleted"))}


def is_final(row: dict[str, Any]) -> bool:
    return row.get("error") is None


def run(candidates_path: Path, out_path: Path, *, limit: int | None = None,
        get: Getter | None = None, workers: int = config.POINTS_WORKERS) -> int:
    """Fetch points for candidates without a final row. Returns rows written."""
    done = {r["id"] for r in jsonl.read(out_path) if is_final(r)}
    todo = [c["id"] for c in jsonl.read(candidates_path) if c["id"] not in done]
    if limit is not None:
        todo = todo[:limit]
    log.info("showhn points: %d to do, %d already done", len(todo), len(done))
    written = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(fetch_item, i, get=get) for i in todo]
        try:
            for fut in as_completed(futures):
                jsonl.append(out_path, fut.result())
                written += 1
                if written % 500 == 0:
                    log.info("showhn points: %d/%d", written, len(todo))
        except BaseException:
            pool.shutdown(cancel_futures=True)
            raise
    return written


def selected(candidates_path: Path, points_path: Path, *,
             min_points: int = config.MIN_POINTS) -> list[dict[str, Any]]:
    """Candidates with at least ``min_points`` live points, one per project, best first.

    A project posted more than once keeps its highest-scoring post; the other post ids
    are listed in ``also``.
    """
    pts = {r["id"]: r for r in jsonl.read(points_path) if is_final(r)}
    best: dict[str, dict[str, Any]] = {}
    also: dict[str, list[int]] = {}
    for cand in jsonl.read(candidates_path):
        p = pts.get(cand["id"])
        if not p or p["dead"] or p["deleted"] or (p["score"] or 0) < min_points:
            continue
        row = {**cand, "points": p["score"], "comments": p["descendants"] or 0}
        key = cand["key"]
        also.setdefault(key, []).append(cand["id"])
        if key not in best or row["points"] > best[key]["points"]:
            best[key] = row
    out = [{**row, "also": sorted(i for i in also[k] if i != row["id"])} for k, row in best.items()]
    return sorted(out, key=lambda r: (-r["points"], r["id"]))
