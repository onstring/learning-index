"""Show HN stage 7: render projects.json as one static page in the shared site theme.

Writes OUT/index.html, the shared style.css, showhn.css and meta.json (counts for the hub).
"""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader
from markupsafe import Markup

from hnlearn import jsonl
from hnlearn import site as hn_site
from hnlearn.showhn import config

log = logging.getLogger(__name__)

MODEL_KEYS = ("generated_at", "site", "categories", "projects")
ASSETS = ("style.css", "showhn.css")


def embed_json(obj: Any) -> Markup:
    """JSON safe inside a <script> block: no '<', '>' or '&' can reach the HTML parser."""
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return Markup(data.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


def render(projects_path: Path, out_dir: Path) -> dict[str, int]:
    if not projects_path.exists():
        raise FileNotFoundError(f"{projects_path} not found; run showhn-assemble first")
    model = json.loads(projects_path.read_text(encoding="utf-8"))
    jsonl.require_keys(model, MODEL_KEYS, projects_path.name)
    env = Environment(loader=FileSystemLoader(hn_site.HERE / "templates"), autoescape=True,
                      trim_blocks=True, lstrip_blocks=True)
    html = env.get_template("showhn.html").render(
        site=model["site"], built=model["site"].get("checked") or model["generated_at"][:10],
        total=len(model["projects"]),
        build_id=hn_site.build_id(ASSETS),
        data=embed_json({"categories": model["categories"], "projects": model["projects"]}))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.html").write_text(html, encoding="utf-8")
    for asset in ASSETS:
        shutil.copyfile(hn_site.HERE / "static" / asset, out_dir / asset)
    jsonl.write_json(out_dir / "meta.json", {"total": len(model["projects"]),
                                             "min_points": config.MIN_POINTS,
                                             "categories": model["categories"],
                                             "generated_at": model["generated_at"]})
    stats = {"projects": len(model["projects"]), "categories": len(model["categories"])}
    log.info("showhn site: %s -> %s", stats, out_dir)
    return stats
