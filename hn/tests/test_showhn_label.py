from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from hnlearn import jsonl
from hnlearn.showhn import label, rubric


def _files(tmp_path: Path) -> tuple[Path, Path, Path]:
    cands, pts, chk = (tmp_path / n for n in ("c.jsonl", "p.jsonl", "k.jsonl"))
    for i, verdict in ((1, "live"), (2, "review"), (3, "dead"), (4, "retry")):
        jsonl.append(cands, {"id": i, "key": f"p{i}.com", "nurl": f"p{i}.com",
                             "url": f"https://p{i}.com", "title": f"Show HN: P{i} – a tool",
                             "date": "2024-01-01", "text": "I made this"})
        jsonl.append(pts, {"id": i, "score": 300, "descendants": 20, "dead": False,
                           "deleted": False, "error": None})
        jsonl.append(chk, {"id": i, "kind": "web", "verdict": verdict, "status": 200,
                           "title": f"P{i}", "snippet": "page"})
    return cands, pts, chk


def _clef(choice: str) -> Any:
    def transport(path: str, body: dict[str, Any], timeout: float) -> dict[str, Any]:
        assert path == "/v1/systemone" and "category" in body["questions"]
        return {"answers": {"category": {"choice": choice, "probabilities": {choice: 0.9},
                                         "confidence": 0.9}}}
    return transport


def _chat(reply: dict[str, Any]) -> Any:
    def transport(path: str, body: dict[str, Any], timeout: float) -> dict[str, Any]:
        assert path == "/api/chat"
        return {"message": {"content": json.dumps(reply)}}
    return transport


def test_classify_labels_only_shown_projects_and_resumes(tmp_path: Path) -> None:
    cands, pts, chk = _files(tmp_path)
    out = tmp_path / "clef.jsonl"
    stats = label.run(label.classify_one, cands, pts, chk, out, transport=_clef("web"))
    assert stats == {"labelled": 2, "failed": 0}
    assert {r["id"]: r["category"] for r in jsonl.read(out)} == {1: "web", 2: "web"}
    assert label.run(label.classify_one, cands, pts, chk, out,
                     transport=_clef("web"))["labelled"] == 0


def test_unknown_category_becomes_other(tmp_path: Path) -> None:
    cands, pts, chk = _files(tmp_path)
    out = tmp_path / "clef.jsonl"
    label.run(label.classify_one, cands, pts, chk, out, transport=_clef("cooking"), limit=1)
    assert next(jsonl.read(out))["category"] == "other"


def test_describe_rejects_non_chinese_blurbs_and_retries(tmp_path: Path) -> None:
    cands, pts, chk = _files(tmp_path)
    out = tmp_path / "blurbs.jsonl"
    stats = label.run(label.describe_one, cands, pts, chk, out,
                      transport=_chat({"name": "P1", "blurb": "An English blurb"}))
    assert stats == {"labelled": 0, "failed": 2}
    assert len(list(jsonl.read(label.errors_path(out)))) == 2
    stats = label.run(label.describe_one, cands, pts, chk, out,
                      transport=_chat({"name": "", "blurb": "一个命令行工具，帮开发者管理配置。"}))
    assert stats == {"labelled": 2, "failed": 0}
    first = next(jsonl.read(out))
    assert first["name"] == "P1" and first["blurb"].startswith("一个")


@pytest.mark.parametrize(("name", "title", "url", "ok"), [
    # a blog-post title in the URL path does not count
    ("Creation", "Show HN: I made an open-source laptop from scratch",
     "https://www.byran.ee/posts/creation/", False),
    ("Byran Laptop", "Show HN: I made an open-source laptop", "https://byran.ee/x", True),
    ("YTCH", "Show HN: If YouTube had actual channels", "https://ytch.xyz", True),
    ("Puter", "Show HN: An internet OS", "https://github.com/heyputer/puter", True),
    ("HeyPuter", "Show HN: An internet OS", "https://github.com/heyputer/puter", True),
    ("Go", "Show HN: Go", "https://go.dev", False),  # too short to judge: fall back
])
def test_name_supported(name: str, title: str, url: str, ok: bool) -> None:
    assert label.name_supported(name, title, url) is ok


def test_unsupported_name_falls_back_to_title() -> None:
    out = label.clean_reply({"name": "Creation", "blurb": "开源笔记本电脑。"},
                            "Show HN: I made an open-source laptop", "https://byran.ee/x")
    assert out["name"] == "I made an open-source laptop"


def test_clean_reply_requires_blurb() -> None:
    with pytest.raises(ValueError, match="empty blurb"):
        label.clean_reply({"name": "x", "blurb": " "}, "Show HN: x")


@pytest.mark.parametrize(("title", "name"), [
    ("Show HN: Foo – a fast thing", "Foo"), ("Show HN: Foo, a fast thing", "Foo"),
    ("SHOW HN - Bar: baz", "Bar"), ("Show HN:Qux", "Qux"),
    ("Show HN: I made a | thing", "I made a"),
])
def test_fallback_name(title: str, name: str) -> None:
    assert rubric.fallback_name(title) == name


def test_state_text_uses_github_fields_and_skips_bot_walls() -> None:
    proj = {"title": "Show HN: X", "url": "https://github.com/a/x", "date": "2024-01-01",
            "points": 300, "comments": 20, "text": ""}
    gh = rubric.state_text(proj, {"kind": "github", "description": "A tool", "stars": 5})
    assert "GitHub description: A tool" in gh and "GitHub stars: 5" in gh
    wall = rubric.state_text(proj, {"kind": "web", "title": "Just a moment...", "snippet": "x"})
    assert "Page title" not in wall


def test_label_redone_when_project_url_changes(tmp_path: Path) -> None:
    cands, pts, chk = _files(tmp_path)
    out = tmp_path / "clef.jsonl"
    label.run(label.classify_one, cands, pts, chk, out, transport=_clef("web"))
    assert {r["nurl"] for r in jsonl.read(out)} == {"p1.com", "p2.com"}
    rows = [{**c, "nurl": "new.com"} if c["id"] == 1 else c for c in jsonl.read(cands)]
    jsonl.replace_with(cands, rows)
    assert label.run(label.classify_one, cands, pts, chk, out,
                     transport=_clef("games"))["labelled"] == 1
