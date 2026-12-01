"""Show HN stage 6: join the stage outputs into projects.json, best first."""

from __future__ import annotations

import logging
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from hnlearn import jsonl, text
from hnlearn.showhn import config, label, rubric

log = logging.getLogger(__name__)

HN_ITEM = "https://news.ycombinator.com/item?id="
_OPEN_SOURCE = re.compile(r"github\.com/|gitlab\.com/|codeberg\.org/|sr\.ht/|open[- ]source", re.I)


def run(candidates_path: Path, points_path: Path, check_path: Path, clef_path: Path,
        blurbs_path: Path, out_path: Path) -> dict[str, int]:
    """Write projects.json from every shown project that has a category and a blurb."""
    clef = {r["id"]: r for r in jsonl.read(clef_path)}
    blurbs = {r["id"]: r for r in jsonl.read(blurbs_path)}
    projects, unlabelled, checked = [], 0, []
    for proj, chk in label.shown_projects(candidates_path, points_path, check_path):
        if proj["id"] not in clef or proj["id"] not in blurbs:
            unlabelled += 1
            continue
        checked.append(chk.get("checked_at") or "")
        projects.append(build_project(proj, chk, clef[proj["id"]], blurbs[proj["id"]]))
    model = {"generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
             "site": {"name": config.SITE_NAME, "tagline": config.SITE_TAGLINE,
                      "min_points": config.MIN_POINTS, "dataset_end": config.DATASET_END,
                      "checked": max(checked, default="")[:10]},
             "categories": category_counts(projects), "projects": projects}
    jsonl.write_json(out_path, model)
    stats = {"projects": len(projects), "unlabelled": unlabelled,
             "github": sum(p["kind"] == "github" for p in projects),
             "moved": sum(p["moved"] for p in projects)}
    log.info("showhn assemble: %s", stats)
    return stats


def build_project(proj: dict[str, Any], chk: dict[str, Any], clef: dict[str, Any],
                  blurb: dict[str, Any]) -> dict[str, Any]:
    link = chk.get("link") or proj["url"]
    homepage = chk.get("homepage_link")
    return {
        "id": proj["id"], "name": blurb["name"], "title": rubric.strip_prefix(proj["title"]),
        "blurb": blurb["blurb"], "url": link, "host": text.host_of(text.normalise_url(link)),
        "hn": f"{HN_ITEM}{proj['id']}", "points": proj["points"], "comments": proj["comments"],
        "date": proj["date"], "year": proj["year"], "category": clef["category"],
        "kind": chk.get("kind", "web"), "stars": chk.get("stars"),
        "archived": bool(chk.get("archived")),
        "homepage": homepage if homepage and text.is_http_url(homepage) else None,
        "moved": bool(chk.get("redirected")),
        "open_source": chk.get("kind") == "github"
        or bool(_OPEN_SOURCE.search(f"{proj['title']} {proj.get('text') or ''}")),
    }


def category_counts(projects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts = Counter(p["category"] for p in projects)
    return [{"key": k, "label": rubric.CATEGORY_LABELS[k], "count": counts[k]}
            for k in rubric.CATEGORIES if counts.get(k)]
