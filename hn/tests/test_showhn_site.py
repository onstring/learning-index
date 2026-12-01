from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from hnlearn import jsonl
from hnlearn import site as hn_site
from hnlearn.showhn import assemble, site

EVIL = "</script><script>alert(1)</script><!--"


@pytest.fixture
def projects_json(tmp_path: Path) -> Path:
    files = {n: tmp_path / f"{n}.jsonl" for n in ("c", "p", "k", "clef", "b")}
    rows = [(1, "github.com/a/b", "github", "live", "dev_tools"),
            (2, "moved.com", "web", "review", "games"),
            (3, "gone.com", "web", "dead", "web"),
            (4, "nolabel.com", "web", "live", "web")]
    for i, nurl, kind, verdict, cat in rows:
        jsonl.append(files["c"], {"id": i, "key": nurl, "nurl": nurl, "url": f"https://{nurl}",
                                  "title": f"Show HN: P{i} {EVIL}", "date": f"202{i}-01-01",
                                  "year": 2020 + i, "text": "open source!" if i == 2 else ""})
        jsonl.append(files["p"], {"id": i, "score": 1000 - i, "descendants": 10 * i,
                                  "dead": False, "deleted": False, "error": None})
        jsonl.append(files["k"], {"id": i, "kind": kind, "verdict": verdict,
                                  "redirected": verdict == "review",
                                  "checked_at": f"2026-12-0{i}T00:00:00+00:00",
                                  "link": "https://new.example/" if verdict == "review"
                                  else f"https://{nurl}",
                                  "stars": 4321 if kind == "github" else None,
                                  "archived": kind == "github",
                                  "homepage_link": "https://b.dev" if kind == "github" else None})
        if i != 4:
            jsonl.append(files["clef"], {"id": i, "category": cat})
            jsonl.append(files["b"], {"id": i, "name": f"P{i}", "blurb": f"项目 {i} {EVIL}"})
    out = tmp_path / "projects.json"
    stats = assemble.run(files["c"], files["p"], files["k"], files["clef"], files["b"], out)
    assert stats == {"projects": 2, "unlabelled": 1, "github": 1, "moved": 1}
    return out


def test_assemble_keeps_shown_labelled_projects(projects_json: Path) -> None:
    model = json.loads(projects_json.read_text(encoding="utf-8"))
    p1, p2 = model["projects"]
    assert p1["id"] == 1 and p1["points"] == 999 and p1["open_source"] is True
    assert p1["archived"] is True and p1["stars"] == 4321 and p1["homepage"] == "https://b.dev"
    assert p1["hn"] == "https://news.ycombinator.com/item?id=1"
    assert p1["title"].startswith("P1") and p1["category"] == "dev_tools"
    assert p2["moved"] is True and p2["url"] == "https://new.example/"
    assert p2["host"] == "new.example" and p2["open_source"] is True
    assert [c["key"] for c in model["categories"]] == ["dev_tools", "games"]
    assert model["categories"][0]["label"] == "开发者工具"


def test_render_writes_page_assets_and_meta(projects_json: Path, tmp_path: Path) -> None:
    out = tmp_path / "site" / "showhn"
    assert site.render(projects_json, out) == {"projects": 2, "categories": 2}
    html = (out / "index.html").read_text(encoding="utf-8")
    # data cannot close the script block or open a comment
    data = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)
    assert data and "<" not in data.group(1) and "&" not in data.group(1)
    assert json.loads(data.group(1))["projects"][0]["blurb"].endswith(EVIL)
    assert html.count("</script>") == 2 and "alert(1)</script>" not in html
    assert "{%" not in html and "{{" not in html
    # shared sidebar shell, cross-links, separate favourites key, cache-busted assets
    assert 'href="../index.html"' in html and 'href="../hn/index.html"' in html
    assert 'href="../reddit/index.html"' in html
    assert '"showhn:favourites"' in html and 'href="#fav"' in html
    build = hn_site.build_id(site.ASSETS)
    assert f'style.css?v={build}' in html and f'showhn.css?v={build}' in html
    assert (out / "style.css").read_bytes() == (hn_site.HERE / "static" / "style.css").read_bytes()
    assert (out / "showhn.css").exists()
    # the page states when liveness was checked: the latest check among shown projects
    assert "2026-12-02 检查时仍可访问" in html
    assert "Object.create(null)" in html
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    assert meta["total"] == 2 and meta["min_points"] == 200


def test_showhn_css_does_not_change_the_hn_build() -> None:
    assert "showhn.css" not in hn_site.ASSETS
    assert hn_site.build_id() != hn_site.build_id(site.ASSETS)


def test_render_missing_input(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="showhn-assemble"):
        site.render(tmp_path / "nope.json", tmp_path / "out")
