"""Show HN stage 1: a loose pre-filter of Show HN posts from the DuckDB stories table.

The dataset's scores are stale in some months (see ``config.STALE_WINDOWS``), so those
months are admitted on recomputed comment counts. The real cut happens in ``points``.
"""

from __future__ import annotations

import contextlib
import html
import logging
import re
from pathlib import Path
from typing import Any

import duckdb

from hnlearn import jsonl, text
from hnlearn.showhn import config

log = logging.getLogger(__name__)

_TITLE = re.compile(config.TITLE_REGEX)
_HREF = re.compile(r"""href\s*=\s*"([^"]+)\"""", re.I)
_BARE = re.compile(r"https?://[^\s\"'<>]+")
_GITHUB_REPO = re.compile(r"^github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9._-]+)")
HN_HOSTS = ("news.ycombinator.com", "hn.algolia.com", "ycombinator.com")


def is_show_hn(title: str) -> bool:
    """True for a Show HN title, allowing the common spelling and punctuation variants."""
    return bool(_TITLE.match(title or ""))


def is_hn_url(url: str) -> bool:
    host = text.host_of(text.normalise_url(url))
    return any(host == h or host.endswith("." + h) for h in HN_HOSTS)


def link_from_text(markup: str) -> str | None:
    """First non-HN http(s) link in a post's HTML text: hrefs first, then bare URLs."""
    if not markup:
        return None
    unescaped = html.unescape(markup)
    found = [html.unescape(h) for h in _HREF.findall(markup)] + _BARE.findall(unescaped)
    for url in found:
        url = url.rstrip(".,;:!?)")
        if text.is_http_url(url) and not is_hn_url(url):
            return url
    return None


def project_key(nurl: str) -> str:
    """Dedupe key: a GitHub repo however it was linked, else the normalised URL."""
    m = _GITHUB_REPO.match(nurl)
    if m:
        repo = m.group(2).lower().removesuffix(".git")
        return f"github.com/{m.group(1).lower()}/{repo}"
    return nurl


def _stale_sql() -> str:
    parts = []
    for start, end in config.STALE_WINDOWS:
        cond = f"epoch(s.time) >= {config.epoch(start)}"
        if end:
            cond += f" AND epoch(s.time) < {config.epoch(end)}"
        parts.append(f"({cond})")
    return " OR ".join(parts)


QUERY = f"""
WITH sh AS (
  SELECT s.id, s.title, s.url, s.text, s.score, s.time, ({_stale_sql()}) AS stale
  FROM stories s
  WHERE NOT s.dead AND NOT s.deleted AND s.title IS NOT NULL AND regexp_matches(s.title, $re)
), cc AS (
  SELECT root AS id, count(*) AS n FROM comment_root
  WHERE root IN (SELECT id FROM sh) GROUP BY 1
)
SELECT sh.id, sh.title, sh.url, sh.text, coalesce(sh.score, 0) AS score,
       coalesce(cc.n, 0) AS comments, sh.stale,
       strftime(sh.time, '%Y-%m-%d') AS date, year(sh.time) AS year
FROM sh LEFT JOIN cc USING (id)
WHERE (sh.stale AND coalesce(cc.n, 0) >= $stale_min)
   OR (NOT sh.stale AND (coalesce(sh.score, 0) >= $min_score OR coalesce(cc.n, 0) >= $min_comments))
ORDER BY score DESC, comments DESC, sh.id
"""


def mine(db_path: Path, out_path: Path, *, limit: int | None = None) -> int:
    """Write candidate rows to ``out_path`` (replacing it). Returns the row count."""
    if not db_path.exists():
        raise FileNotFoundError(f"{db_path} not found; run build_db first")
    params = {"re": config.TITLE_REGEX, "stale_min": config.STALE_MIN_COMMENTS,
              "min_score": config.PRE_MIN_SCORE, "min_comments": config.PRE_MIN_COMMENTS}
    with contextlib.closing(duckdb.connect(str(db_path), read_only=True)) as con:
        cur = con.execute(QUERY, params)
        cols = [d[0] for d in cur.description]
        records = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
    rows = [row for rec in records if (row := candidate_row(rec)) is not None]
    if limit is not None:
        rows = rows[:limit]
    n = jsonl.replace_with(out_path, rows)
    log.info("showhn candidates: %d of %d posts have a project link", n, len(records))
    return n


def candidate_row(rec: dict[str, Any]) -> dict[str, Any] | None:
    """One candidate from a query record, or None when no project link can be found."""
    url, source = (rec["url"] or "").strip(), "url"
    if not text.is_http_url(url) or is_hn_url(url):
        url, source = link_from_text(rec["text"] or ""), "text"
    if not url:
        return None
    nurl = text.normalise_url(url)
    return {"id": rec["id"], "title": text.unescape_hn(rec["title"]).strip(), "url": url,
            "nurl": nurl, "host": text.host_of(nurl), "key": project_key(nurl), "source": source,
            "date": rec["date"], "year": rec["year"], "score_ds": rec["score"],
            "comments_ds": rec["comments"], "stale": bool(rec["stale"]),
            "text": text.truncate(text.html_to_text(rec["text"] or ""), config.TEXT_CHARS)}
