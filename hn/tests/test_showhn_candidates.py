from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from hnlearn import build_db, jsonl
from hnlearn.showhn import candidates

# (id, type, by, time, text, parent, url, score, descendants, title, dead)
STORIES = [
    # normal month, high score: in
    (1, 1, "a", "2021-03-01 10:00:00", "", None, "https://www.foo.dev/", 300, 0,
     "Show HN: Foo, a thing", False),
    # normal month, low score, few comments: out
    (2, 1, "b", "2021-03-02 10:00:00", "", None, "https://bar.io", 20, 0,
     "Show HN: Bar", False),
    # stale month, stale score, 20 comments: in on comments
    (3, 1, "c", "2023-05-01 10:00:00", "", None, "https://baz.app", 2, 0,
     "SHOW HN - Baz", False),
    # text post with the link in the text: in
    (4, 1, "d", "2021-04-01 10:00:00",
     'I built <a href="https:&#x2F;&#x2F;news.ycombinator.com&#x2F;item?id=1">x</a> and '
     '<a href="https:&#x2F;&#x2F;qux.com&#x2F;app" rel="nofollow">qux.com&#x2F;app</a>',
     None, "", 500, 0, "Show HN:Qux", False),
    # text post with no link: out
    (5, 1, "e", "2021-04-02 10:00:00", "just words", None, "", 500, 0, "Show HN: Words", False),
    # not a Show HN: out
    (6, 1, "f", "2021-04-03 10:00:00", "", None, "https://x.com/a", 900, 0,
     "Ask HN: Show HN etiquette?", False),
    # dead: out
    (7, 1, "g", "2021-04-04 10:00:00", "", None, "https://dead.com", 900, 0,
     "Show HN: Dead", True),
    # HN vote link as url: out
    (8, 1, "h", "2021-04-05 10:00:00", "", None, "https://news.ycombinator.com/vote?id=1", 900, 0,
     "Show HN: Vote for me", False),
]


@pytest.fixture
def db(tmp_path: Path) -> Path:
    root = tmp_path / "dataset"
    con = duckdb.connect()
    con.execute("""CREATE TABLE t (id BIGINT, type TINYINT, "by" VARCHAR, time TIMESTAMP,
                   text VARCHAR, parent BIGINT, url VARCHAR, score INTEGER,
                   descendants INTEGER, title VARCHAR, dead BOOLEAN, deleted BOOLEAN)""")
    for r in STORIES:
        con.execute("INSERT INTO t VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, false)", list(r))
    # 20 comments on story 3 (one nested), 5 on story 2
    for i in range(20):
        parent = 3 if i == 0 else 1000
        con.execute("INSERT INTO t VALUES (?, 2, 'u', '2023-05-01 11:00:00', 'hi', ?, '', "
                    "NULL, NULL, '', false, false)", [1000 + i, parent])
    for i in range(5):
        con.execute("INSERT INTO t VALUES (?, 2, 'u', '2021-03-02 11:00:00', 'hi', 2, '', "
                    "NULL, NULL, '', false, false)", [2000 + i])
    d = root / "data" / "2021"
    d.mkdir(parents=True)
    con.execute(f"COPY t TO '{d / '2021-01.parquet'}'")
    db_path = tmp_path / "hn.duckdb"
    build_db.build(root, db_path)
    return db_path


@pytest.mark.parametrize("title", ["Show HN: Foo", "show hn : foo", "SHOW HN - Foo", "Show HN:Foo",
                                   "  Show HN – Foo", "ShowHN: Foo"])
def test_is_show_hn_accepts_variants(title: str) -> None:
    assert candidates.is_show_hn(title)


@pytest.mark.parametrize("title", ["Ask HN: Show HN etiquette?", "Showing HN some love",
                                   "Show HNer posts", "Tell HN: show hn is great", ""])
def test_is_show_hn_rejects_others(title: str) -> None:
    assert not candidates.is_show_hn(title)


def test_link_from_text_skips_hn_and_unescapes() -> None:
    markup = ('see <a href="https:&#x2F;&#x2F;news.ycombinator.com&#x2F;item?id=1">hn</a> '
              '<a href="https:&#x2F;&#x2F;qux.com&#x2F;app?a=1&amp;b=2">x</a>')
    assert candidates.link_from_text(markup) == "https://qux.com/app?a=1&b=2"


def test_link_from_text_finds_bare_urls_and_none() -> None:
    assert candidates.link_from_text("try it at https://bare.example.org/x.") == \
        "https://bare.example.org/x"
    assert candidates.link_from_text("no links here") is None
    assert candidates.link_from_text("") is None


def test_project_key_collapses_github_paths() -> None:
    assert candidates.project_key("github.com/Foo/Bar/tree/main/x") == "github.com/foo/bar"
    assert candidates.project_key("github.com/foo/bar.git") == "github.com/foo/bar"
    assert candidates.project_key("foo.dev/app") == "foo.dev/app"


def test_mine_applies_period_rules_and_text_links(db: Path, tmp_path: Path) -> None:
    out = tmp_path / "cands.jsonl"
    n = candidates.mine(db, out)
    rows = {r["id"]: r for r in jsonl.read(out)}
    assert n == len(rows) == 3
    assert set(rows) == {1, 3, 4}
    assert rows[1]["nurl"] == "foo.dev" and rows[1]["source"] == "url"
    assert rows[3]["comments_ds"] == 20 and rows[3]["stale"] is True
    assert rows[4]["url"] == "https://qux.com/app" and rows[4]["source"] == "text"
    assert rows[4]["host"] == "qux.com" and rows[4]["year"] == 2021
    assert rows[4]["text"].startswith("I built")
    # highest dataset score first, so a --limit pilot sees likely keepers
    assert [r["id"] for r in jsonl.read(out)][0] == 4


def test_mine_limit(db: Path, tmp_path: Path) -> None:
    out = tmp_path / "cands.jsonl"
    assert candidates.mine(db, out, limit=1) == 1


def test_mine_missing_db(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        candidates.mine(tmp_path / "nope.duckdb", tmp_path / "out.jsonl")
