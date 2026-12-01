"""GitHub repository checks: does the repo still exist, is it archived, stars, homepage.

With ``GITHUB_TOKEN`` set the REST API is used (5,000 requests an hour). Without a token
the public repo page is read instead, since the anonymous API allows only 60 an hour.
"""

from __future__ import annotations

import html
import http.client
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any, NamedTuple

from hnlearn import config as base
from hnlearn import text
from hnlearn.showhn import config

_REPO = re.compile(r"^github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100})(?:/|$)")
RESERVED_OWNERS = frozenset({
    "orgs", "sponsors", "marketplace", "features", "topics", "collections", "apps", "settings",
    "about", "pricing", "site", "login", "join", "explore", "trending", "events", "readme",
    "enterprise", "customer-stories", "security", "team", "github-copilot", "codespaces",
    "pulls", "issues", "notifications", "new", "search", "users"})
_ARCHIVED = re.compile(r'"isArchived":true|This repository (?:was|has been) archived')
_STARS = re.compile(r'"stargazerCount":(\d+)')
_HOMEPAGE = re.compile(r'class="websiteLink[^"]*"[^>]*\btitle="(https?://[^"]+)"')
_OG_DESC = re.compile(r'<meta\s+property="og:description"\s+content="([^"]*)"', re.I)
_GENERIC_DESC = re.compile(r"\s*Contribute to [\w.-]+/[\w.-]+ development by creating an account "
                           r"on GitHub\.\s*$")
_SHORTCODE = re.compile(r":[a-z0-9_+-]+:")


class Response(NamedTuple):
    status: int | None
    final_url: str
    headers: Mapping[str, str]
    body: bytes
    error: str | None = None


Getter = Callable[[str, Mapping[str, str]], Response]


def parse_repo(nurl: str) -> tuple[str, str] | None:
    """(owner, repo) for a github.com repo URL in normalised form, else None."""
    m = _REPO.match(nurl)
    if not m or m.group(1).lower() in RESERVED_OWNERS:
        return None
    repo = m.group(2).removesuffix(".git")
    return (m.group(1), repo) if repo and repo not in (".", "..") else None


API_HOST = "api.github.com"


class _ApiRedirect(urllib.request.HTTPRedirectHandler):
    """Keep ``Authorization`` on a redirect only when it stays on https://api.github.com.

    A renamed repo answers 301 to ``/repositories/<id>``; without the token that second
    call is anonymous and soon hits the 60-an-hour limit (403).
    """

    def redirect_request(self, req: urllib.request.Request, fp: Any, code: int, msg: str,
                         headers: Any, newurl: str) -> urllib.request.Request | None:
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        auth = req.unredirected_hdrs.get("Authorization")
        target = urllib.parse.urlsplit(newurl)
        if new is not None and auth and target.scheme == "https" \
                and target.hostname == API_HOST:
            new.add_unredirected_header("Authorization", auth)
        return new


_OPENER = urllib.request.build_opener(_ApiRedirect())


def http_get(url: str, headers: Mapping[str, str]) -> Response:
    """GET a github.com URL, following redirects. Never raises.

    ``Authorization`` is sent on to a redirect target only on https://api.github.com.
    """
    plain = {k: v for k, v in headers.items() if k.lower() != "authorization"}
    req = urllib.request.Request(url, headers={"User-Agent": base.FETCH_USER_AGENT, **plain})
    for k, v in headers.items():
        if k.lower() == "authorization":
            req.add_unredirected_header(k, v)
    try:
        with _OPENER.open(req, timeout=base.FETCH_TIMEOUT_S) as resp:
            return Response(resp.status, resp.geturl(), dict(resp.headers),
                            resp.read(config.GITHUB_MAX_BYTES))
    except urllib.error.HTTPError as e:
        hdrs = dict(e.headers or {})
        e.close()
        return Response(e.code, e.geturl() or url, hdrs, b"")
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
        reason = getattr(e, "reason", e)
        return Response(None, url, {}, b"", f"{type(e).__name__}: {str(reason)[:120]}")


def _wait_s(resp: Response, attempt: int) -> float | None:
    """Seconds to wait before retrying a rate-limited answer, or None if it is not one.

    Parallel API calls trip GitHub's secondary limit (about 900 requests a minute), which
    answers 403 or 429, sometimes with ``Retry-After``.
    """
    if resp.status not in (403, 429):
        return None
    headers = {k.lower(): v for k, v in resp.headers.items()}
    try:
        wait = float(headers.get("retry-after", ""))
    except ValueError:
        wait = config.GITHUB_BACKOFF_S * 2 ** attempt
    return min(wait, config.GITHUB_BACKOFF_MAX_S)


def get_with_backoff(get: Getter, url: str, headers: Mapping[str, str], *,
                     sleep: Callable[[float], None] = time.sleep) -> Response:
    """``get``, retried with backoff while GitHub says the client is going too fast."""
    resp = get(url, headers)
    for attempt in range(config.GITHUB_RETRIES):
        wait = _wait_s(resp, attempt)
        if wait is None:
            break
        sleep(wait)
        resp = get(url, headers)
    return resp


def check_repo(owner: str, repo: str, *, token: str | None = None,
               get: Getter | None = None,
               sleep: Callable[[float], None] | None = None) -> dict[str, Any]:
    """Repo state as a row: status, verdict hint, link, archived, stars, description, homepage."""
    getter, pause = get or http_get, sleep or time.sleep

    def fetch(url: str, headers: Mapping[str, str]) -> Response:
        return get_with_backoff(getter, url, headers, sleep=pause)

    if token:
        resp = fetch(config.GITHUB_API.format(owner=owner, repo=repo),
                     {"Authorization": f"Bearer {token}",
                      "Accept": "application/vnd.github+json",
                      "X-GitHub-Api-Version": "2022-11-28"})
        info = _from_api(resp)
    else:
        resp = fetch(f"https://github.com/{owner}/{repo}", {"Accept": "text/html"})
        info = _from_page(resp)
    verdict = _verdict(resp.status)
    if info.pop("private", False):  # only visible through the token: not public any more
        verdict = "dead"
    return {"kind": "github", "mode": "api" if token else "page", "status": resp.status,
            "error": resp.error, "verdict": verdict, **info,
            "link": info.get("link") or f"https://github.com/{owner}/{repo}"}


def _verdict(status: int | None) -> str:
    if status == 200:
        return "live"
    if status in config.DEAD_STATUSES or status == 451:  # 451: blocked for legal reasons
        return "dead"
    return "retry"  # rate limit, server error, no answer


def _from_api(resp: Response) -> dict[str, Any]:
    if resp.status != 200:
        return {}
    try:
        data = json.loads(resp.body)
    except ValueError:
        return {}
    homepage = (data.get("homepage") or "").strip()
    link = data.get("html_url") or ""
    return {"link": link if text.is_http_url(link) else None,
            "private": bool(data.get("private")), "archived": bool(data.get("archived")),
            "stars": data.get("stargazers_count"),
            "description": clean_description(data.get("description") or ""),
            "homepage": homepage if text.is_http_url(homepage) else None}


def _from_page(resp: Response) -> dict[str, Any]:
    if resp.status != 200:
        return {}
    markup = resp.body.decode("utf-8", "replace")
    stars = _STARS.search(markup)
    homepage = _HOMEPAGE.search(markup)
    desc = _OG_DESC.search(markup)
    final = resp.final_url if parse_repo(text.normalise_url(resp.final_url)) else None
    return {"link": final, "archived": bool(_ARCHIVED.search(markup)),
            "stars": int(stars.group(1)) if stars else None,
            "description": clean_description(html.unescape(desc.group(1)) if desc else ""),
            "homepage": html.unescape(homepage.group(1)) if homepage else None}


def clean_description(desc: str) -> str | None:
    """Repo description without GitHub's generic suffix or emoji shortcodes."""
    d = _SHORTCODE.sub("", _GENERIC_DESC.sub("", desc))
    d = " ".join(d.split())
    return text.truncate(d, 300) if d else None
