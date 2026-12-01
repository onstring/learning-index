"""Show HN stage 3: is each selected project still online?

Verdicts:
  live    answers (200, or a bot wall 403/429) on the same site
  review  answers, but after a redirect to a related site (renamed or moved); shown, listed
  dead    404/410, soft 404, parked domain, a domain now hosting a gambling or spam site, or a
          redirect to an unrelated site; or no answer (including DNS failure and 5xx)
          on runs at least ``NO_ANSWER_MIN_GAP_H`` hours apart
  retry   no answer or a server error this time; checked again on the next run

Only ``dead`` drops a project, so a flaky site is not removed on one bad run.
"""

from __future__ import annotations

import logging
import os
import re
import urllib.parse
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from hnlearn import config as base
from hnlearn import fetch, jsonl, text
from hnlearn.assemble import link_target, same_site
from hnlearn.showhn import config, github, points

log = logging.getLogger(__name__)

# full URL -> fetch.fetch_one-shaped page row
Fetcher = Callable[[str], dict[str, Any]]
VERDICTS = ("live", "dead", "review", "retry")
PAGE_KEYS = ("status", "error", "final_url", "title", "description", "snippet")
_PUNCT = re.compile(r"[^a-z0-9 ]+")
SHORT_PAGE_CHARS = 800
REDIRECTED = "redirects to another site"
UNRELATED = "redirects to an unrelated site"
HIJACKED = "domain now hosts a gambling or spam site"
INCOMPLETE_CHAIN = "unable to get local issuer certificate"
_SPAM = re.compile(config.SPAM_TITLE)
_SPAM_HOST = re.compile(config.SPAM_HOST)
SHUT_DOWN = "project has shut down"
_WORD = re.compile(r"[^a-z0-9]+")
_SECOND_LEVEL = frozenset(("co", "com", "org", "net", "ac", "gov", "edu"))


def _host_matches(host: str, hosts: tuple[str, ...], suffixes: tuple[str, ...] = ()) -> bool:
    return any(host == h or host.endswith("." + h) for h in hosts) or host.endswith(suffixes)


def is_parked(p: dict[str, Any]) -> bool:
    """A domain-parking or for-sale page: a redirect to a parking host, or a short page
    that says so. A long page (say a Show HN domain tool) never counts on phrases alone.
    """
    final_host = text.host_of(text.normalise_url(p.get("final_url") or ""))
    if final_host and _host_matches(final_host, config.PARKED_HOSTS):
        return True
    snippet = (p.get("snippet") or "").lower()
    if len(snippet) >= SHORT_PAGE_CHARS:
        return False
    head = f"{p.get('title') or ''} {p.get('description') or ''}".lower()
    return any(ph in head or ph in snippet for ph in config.PARKED_PHRASES)


def is_soft_404(p: dict[str, Any]) -> bool:
    """A 200 answer whose title says the page is missing."""
    t = " ".join(_PUNCT.sub(" ", (p.get("title") or "").lower()).split())
    return bool(t) and (t == "404" or ("not found" in t and len(t) < 60)
                        or t in config.SOFT_404_TITLES)


def is_hijacked(p: dict[str, Any]) -> bool:
    """A lapsed domain now serving a gambling or spam site (by its title or its host)."""
    host = text.host_of(text.normalise_url(p.get("final_url") or ""))
    return bool(_SPAM.search(f"{p.get('title') or ''} {p.get('description') or ''}")
                or (host and _SPAM_HOST.search(host)))


def is_shut_down(p: dict[str, Any]) -> bool:
    """A page that announces the project has closed."""
    title = (p.get("title") or "").lower()
    return any(ph in title for ph in config.SHUTDOWN_PHRASES)


def _brand(host: str) -> str:
    """The name part of a host: ``trennd`` for trennd.co, ``foo`` for foo.github.io."""
    labels = host.removeprefix("www.").split(".")
    if _host_matches(host, (), config.SHARED_HOST_SUFFIXES) or len(labels) < 2:
        return labels[0]
    if len(labels) >= 3 and labels[-2] in _SECOND_LEVEL:
        return labels[-3]
    return labels[-2]


def _tokens(s: str) -> set[str]:
    return {t for t in _WORD.split(s.lower()) if len(t) >= 4
            and t not in config.REDIRECT_STOPWORDS}


def related_redirect(nurl: str, final: str, hn_title: str, page_title: str) -> bool:
    """Does a cross-site redirect plausibly lead to the same project (renamed or moved)?

    Yes when the two site names share a stem, the old name shows up in the new URL, or
    the HN title and the new page share a distinctive word. A lapsed domain sold on to an
    unrelated site shares none of these.
    """
    src_host = text.host_of(nurl)
    parts = urllib.parse.urlsplit(final.lower())
    dst_host = (parts.hostname or "").removeprefix("www.")
    if config.HOST_MOVES.get(src_host.removeprefix("www.")) == dst_host:
        return True
    src, dst = _brand(src_host), _brand(dst_host)
    if len(src) >= 3 and len(dst) >= 3 and (src in dst or dst in src or src[:5] == dst[:5]):
        return True
    # the old site name in the new host or path; never the query string, and never the old
    # path, which spam redirects copy over verbatim
    if any(t in f"{dst_host}{parts.path}" for t in _tokens(src_host)):
        return True
    return bool(_tokens(f"{hn_title} {src_host}") & _tokens(f"{dst_host} {page_title}"))


def judge_redirect(row: dict[str, Any], proj: dict[str, Any]) -> dict[str, Any]:
    """Turn a redirect to an unrelated site into dead; other rows are unchanged."""
    if row.get("verdict") != "review" or not row.get("redirected"):
        return row
    if related_redirect(proj["nurl"], row.get("link") or "", proj.get("title") or "",
                        row.get("title") or ""):
        return row
    return {**row, "verdict": "dead", "reason": UNRELATED}


def is_no_answer(row: dict[str, Any]) -> bool:
    status = row.get("status")
    return status is None or status >= 500


def web_verdict(p: dict[str, Any]) -> tuple[str, str | None, str]:
    """(verdict, link to show, reason) for one fetched page."""
    status, error = p.get("status"), (p.get("error") or "").lower()
    if status is None:
        if error.startswith("blockedurl"):
            return "dead", None, "blocked URL"
        if any(e in error for e in config.DNS_ERRORS):  # can be a flaky resolver: retry
            return "retry", None, "DNS failure"
        if INCOMPLETE_CHAIN in error:
            # the server answers but omits an intermediate certificate: browsers fetch it
            # themselves and show the site, Python's OpenSSL does not
            return "live", p.get("url") or f"https://{p['nurl']}", "incomplete TLS chain"
        return "retry", None, "no answer"
    if is_parked(p):
        return "dead", None, "parked domain"
    if is_hijacked(p):
        return "dead", None, HIJACKED
    if is_shut_down(p):
        return "dead", None, SHUT_DOWN
    if status in config.DEAD_STATUSES:
        return "dead", None, f"HTTP {status}"
    if status >= 500:
        return "retry", None, f"HTTP {status}"
    if status == 200 and is_soft_404(p):
        return "dead", None, "soft 404"
    final = p.get("final_url") or ""
    if text.is_http_url(final) and not same_site(p["nurl"], final):
        return "review", final, REDIRECTED
    link = link_target(p["nurl"], p)
    if status in base.ELIGIBLE_STATUSES:
        return "live", link, f"HTTP {status}"
    return "review", link, f"HTTP {status}"


def root_fallback_ok(nurl: str) -> bool:
    """A deep link whose site root is the project's own (not a platform or shared host)."""
    host = text.host_of(nurl)
    return nurl != host and not _host_matches(host, config.PLATFORM_HOSTS,
                                              config.SHARED_HOST_SUFFIXES)


def url_variants(nurl: str, original: str | None = None) -> list[str]:
    """URLs to try, in order: as posted, https, https with www, http.

    Normalised URLs drop ``www.``, and some sites answer only on one of the two hosts.
    """
    urls = [original] if original and text.is_http_url(original) else []
    urls += [f"https://{nurl}"]
    if not nurl.startswith("www."):
        urls.append(f"https://www.{nurl}")
    urls.append(f"http://{nurl}")
    return list(dict.fromkeys(urls))


def _rank(p: dict[str, Any], verdict: str) -> int:
    """Preference between variant results: online, then an HTTP answer, then the rest."""
    if verdict in ("live", "review"):
        return 0
    if verdict == "dead" and p.get("status") is not None:
        return 1
    return 2 if verdict == "retry" else 3


def probe(nurl: str, original: str | None, fetcher: Fetcher
          ) -> tuple[dict[str, Any], tuple[str, str | None, str]]:
    """Try each URL variant until one is online; else the most telling failure."""
    best: tuple[int, dict[str, Any], tuple[str, str | None, str]] | None = None
    for url in url_variants(nurl, original):
        p = {**fetcher(url), "nurl": nurl}
        result = web_verdict(p)
        rank = _rank(p, result[0])
        if best is None or rank < best[0]:
            best = (rank, p, result)
        if rank == 0 or result[2] == "blocked URL":
            break
    assert best is not None
    return best[1], best[2]


def check_web(nurl: str, *, original: str | None = None,
              fetcher: Fetcher | None = None) -> dict[str, Any]:
    """Fetch a project URL and judge it; a missing deep link is retried at the site root."""
    fetcher = fetcher or fetch.fetch_one
    p, (verdict, link, reason) = probe(nurl, original, fetcher)
    row = {"kind": "web", **{k: p.get(k) for k in PAGE_KEYS}, "verdict": verdict, "link": link,
           "reason": reason, "redirected": reason == REDIRECTED, "root_fallback": False}
    if verdict == "dead" and reason in ("HTTP 404", "HTTP 410", "soft 404") \
            and root_fallback_ok(nurl):
        rp, (r_verdict, r_link, r_reason) = probe(text.host_of(nurl), None, fetcher)
        if r_verdict == "live":
            row = {**row, **{k: rp.get(k) for k in PAGE_KEYS}, "verdict": "live", "link": r_link,
                   "reason": f"{reason} on the deep link; site root {r_reason}",
                   "root_fallback": True}
    return row


def check_project(proj: dict[str, Any], *, token: str | None = None,
                  fetcher: Fetcher | None = None,
                  gh_get: github.Getter | None = None) -> dict[str, Any]:
    """Check one selected project: its GitHub repo, or its web page."""
    repo = github.parse_repo(proj["nurl"])
    if repo:
        row = github.check_repo(*repo, token=token, get=gh_get)
        row["reason"] = f"GitHub HTTP {row['status']}" if row["status"] else row["error"]
        if row["verdict"] == "live" and row.get("homepage"):
            home = check_web(text.normalise_url(row["homepage"]), original=row["homepage"],
                             fetcher=fetcher)
            row["homepage_link"] = home["link"] if home["verdict"] == "live" else None
    else:
        row = judge_redirect(check_web(proj["nurl"], original=proj.get("url"), fetcher=fetcher),
                             proj)
    return {"id": proj["id"], "key": proj["key"], "nurl": proj["nurl"], **row,
            "checked_at": datetime.now(UTC).isoformat(timespec="seconds")}


def history(path: Path) -> dict[int, list[dict[str, Any]]]:
    rows: dict[int, list[dict[str, Any]]] = {}
    for r in jsonl.read(path):
        rows.setdefault(r["id"], []).append(r)
    return rows


def latest(path: Path) -> dict[int, dict[str, Any]]:
    """The last check row per project id."""
    return {i: rs[-1] for i, rs in history(path).items()}


def _when(row: dict[str, Any]) -> datetime | None:
    try:
        return datetime.fromisoformat(row["checked_at"])
    except (KeyError, TypeError, ValueError):
        return None


def escalate(row: dict[str, Any], previous: list[dict[str, Any]]) -> dict[str, Any]:
    """Turn a no-answer into dead once it repeats on runs far enough apart.

    Back-to-back runs (say after the machine was offline) count once, so an outage on
    this side cannot mark everything dead.
    """
    if row["verdict"] != "retry" or not is_no_answer(row):
        return row
    gap = timedelta(hours=config.NO_ANSWER_MIN_GAP_H)
    runs, last = 1, _when(row)
    for prev in reversed(previous):
        if not is_no_answer(prev):
            break
        when = _when(prev)
        if when is not None and last is not None and last - when >= gap:
            runs, last = runs + 1, when
    if runs >= config.NO_ANSWER_RUNS_DEAD:
        return {**row, "verdict": "dead",
                "reason": f"{row['reason']}; no answer on {runs} runs a day or more apart"}
    return row


def _needs_check(proj: dict[str, Any], past: list[dict[str, Any]] | None, recheck: bool) -> bool:
    if recheck or not past:
        return True
    last = past[-1]
    return last["verdict"] == "retry" or last.get("nurl") != proj["nurl"]


def _safe_check(proj: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    """check_project, but an unexpected error becomes a retry row instead of a crash."""
    try:
        return check_project(proj, **kwargs)
    except Exception as e:  # noqa: BLE001 - one bad row must not stop the stage
        log.exception("showhn check %s failed", proj.get("id"))
        return {"id": proj["id"], "key": proj.get("key"), "nurl": proj.get("nurl"),
                "kind": "error", "status": 0, "verdict": "retry",
                "reason": f"{type(e).__name__}: {str(e)[:120]}",
                "checked_at": datetime.now(UTC).isoformat(timespec="seconds")}


def run(candidates_path: Path, points_path: Path, out_path: Path, *, limit: int | None = None,
        recheck: bool = False, token: str | None = None, fetcher: Fetcher | None = None,
        gh_get: github.Getter | None = None,
        workers: int = config.CHECK_WORKERS) -> dict[str, int]:
    """Check selected projects without a final verdict (all of them with ``recheck``)."""
    token = token if token is not None else (os.environ.get("GITHUB_TOKEN") or None)
    past = history(out_path)
    todo = [p for p in points.selected(candidates_path, points_path)
            if _needs_check(p, past.get(p["id"]), recheck)]
    if limit is not None:
        todo = todo[:limit]
    log.info("showhn check: %d to do (GitHub via %s)", len(todo), "API" if token else "pages")
    stats = dict.fromkeys(VERDICTS, 0)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_safe_check, p, token=token, fetcher=fetcher, gh_get=gh_get): p
                   for p in todo}
        try:
            for fut in as_completed(futures):
                row = escalate(fut.result(), past.get(futures[fut]["id"], []))
                jsonl.append(out_path, row)
                stats[row["verdict"]] += 1
                if sum(stats.values()) % 100 == 0:
                    log.info("showhn check: %s", stats)
        except BaseException:
            pool.shutdown(cancel_futures=True)
            raise
    return stats
