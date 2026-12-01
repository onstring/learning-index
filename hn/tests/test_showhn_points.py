from __future__ import annotations

from pathlib import Path
from typing import Any

from hnlearn import jsonl
from hnlearn.showhn import points


def _cand(id_: int, key: str, score_ds: int = 0) -> dict[str, Any]:
    return {"id": id_, "key": key, "nurl": key, "score_ds": score_ds, "title": f"t{id_}"}


def test_fetch_item_records_score_and_flags() -> None:
    def get(url: str, timeout: float) -> Any:
        assert url.endswith("/item/7.json")
        return {"id": 7, "score": 321, "descendants": 45, "dead": True}

    row = points.fetch_item(7, get=get)
    assert row["id"] == 7 and row["score"] == 321 and row["descendants"] == 45
    assert row["dead"] is True and row["deleted"] is False and row["error"] is None
    assert points.is_final(row)


def test_fetch_item_missing_and_error() -> None:
    gone = points.fetch_item(8, get=lambda u, t: None)
    assert gone["deleted"] is True and points.is_final(gone)

    def boom(url: str, timeout: float) -> Any:
        raise OSError("timed out")

    failed = points.fetch_item(9, get=boom)
    assert failed["error"].startswith("OSError") and not points.is_final(failed)


def test_run_resumes_and_retries_errors(tmp_path: Path) -> None:
    cands, out = tmp_path / "c.jsonl", tmp_path / "p.jsonl"
    for c in (_cand(1, "a"), _cand(2, "b"), _cand(3, "c")):
        jsonl.append(cands, c)
    jsonl.append(out, {"id": 1, "score": 5, "descendants": 0, "dead": False, "deleted": False,
                       "error": None})
    jsonl.append(out, {"id": 2, "score": None, "error": "OSError: x"})
    seen: list[str] = []

    def get(url: str, timeout: float) -> Any:
        seen.append(url)
        return {"score": 250, "descendants": 10}

    assert points.run(cands, out, get=get, workers=2) == 2
    assert sorted(u.rsplit("/", 1)[1] for u in seen) == ["2.json", "3.json"]
    assert points.run(cands, out, get=get, workers=2) == 0


def test_selected_applies_min_points_and_dedupes(tmp_path: Path) -> None:
    cands, pts = tmp_path / "c.jsonl", tmp_path / "p.jsonl"
    for c in (_cand(1, "github.com/a/b"), _cand(2, "github.com/a/b"), _cand(3, "x.com"),
              _cand(4, "dead.com"), _cand(5, "nopoints.com")):
        jsonl.append(cands, c)
    for row in ({"id": 1, "score": 300, "descendants": 10}, {"id": 2, "score": 900,
                                                            "descendants": 50},
                {"id": 3, "score": 150, "descendants": 9},
                {"id": 4, "score": 999, "descendants": 9, "dead": True}):
        jsonl.append(pts, {"dead": False, "deleted": False, "error": None, **row})
    sel = points.selected(cands, pts, min_points=200)
    assert [p["id"] for p in sel] == [2]
    assert sel[0]["points"] == 900 and sel[0]["comments"] == 50
    assert sel[0]["also"] == [1]


def test_fetch_item_survives_truncated_responses() -> None:
    import http.client

    def truncated(url: str, timeout: float) -> Any:
        raise http.client.IncompleteRead(b"{")

    row = points.fetch_item(1, get=truncated)
    assert row["error"].startswith("IncompleteRead") and not points.is_final(row)
