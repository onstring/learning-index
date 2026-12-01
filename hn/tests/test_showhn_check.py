from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from hnlearn import jsonl
from hnlearn.showhn import check, github
from hnlearn.showhn.github import Response
from hnlearn.text import normalise_url


def page(nurl: str, status: int | None = 200, *, final: str | None = None, title: str = "Foo",
         snippet: str = "an app", error: str | None = None, desc: str | None = None
         ) -> dict[str, Any]:
    return {"nurl": nurl, "url": f"https://{nurl}", "status": status, "error": error,
            "final_url": final if final is not None else (f"https://{nurl}" if status else None),
            "title": title, "description": desc, "snippet": snippet}


@pytest.mark.parametrize(("p", "verdict"), [
    (page("foo.dev"), "live"),
    (page("foo.dev", 403, title="Just a moment..."), "live"),
    (page("foo.dev", 429), "live"),
    (page("foo.dev", 404), "dead"),
    (page("foo.dev", 410), "dead"),
    (page("foo.dev", 503), "retry"),
    (page("foo.dev", None, error="TimeoutError: timed out"), "retry"),
    (page("foo.dev", None, error="URLError: [Errno 8] nodename nor servname provided"), "retry"),
    (page("foo.dev", None, error="BlockedURL: private address 10.0.0.1"), "dead"),
    (page("foo.dev", None, error="URLError: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify "
                                 "failed: unable to get local issuer certificate"), "live"),
    (page("foo.dev", None, error="URLError: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify "
                                 "failed: certificate has expired"), "retry"),
    (page("foo.dev", title="foo.dev is for sale | HugeDomains"), "dead"),
    (page("foo.dev", final="https://www.hugedomains.com/domain_profile.cfm?d=foo.dev"), "dead"),
    (page("foo.dev", snippet="This domain may be for sale. Make an offer."), "dead"),
    (page("foo.dev", title="404 - Page Not Found"), "dead"),
    (page("foo.dev", final="https://newname.com/"), "review"),
    (page("foo.dev", final="https://app.foo.dev/login"), "live"),
    (page("foo.dev", 401), "review"),
    (page("foo.dev", 200, title="Buy this domain", snippet="x " * 500), "live"),
])
def test_web_verdict(p: dict[str, Any], verdict: str) -> None:
    assert check.web_verdict(p)[0] == verdict


def test_parked_phrase_in_long_page_text_is_not_parked() -> None:
    long_text = "Search millions of names. Buy this domain or that one. " + "x " * 600
    assert check.web_verdict(page("domainsearch.io", snippet=long_text))[0] == "live"


def test_review_links_to_redirect_target() -> None:
    assert check.web_verdict(page("foo.dev", final="https://newname.com/"))[1] == \
        "https://newname.com/"


def by_nurl(pages: dict[str, dict[str, Any]]) -> Any:
    """A fetcher that serves pages keyed by normalised URL, whatever the scheme or www."""
    return lambda url: pages[normalise_url(url)]


def test_deep_link_404_falls_back_to_root() -> None:
    pages = {"foo.dev/app/x": page("foo.dev/app/x", 404), "foo.dev": page("foo.dev")}
    row = check.check_web("foo.dev/app/x", fetcher=by_nurl(pages))
    assert row["verdict"] == "live" and row["root_fallback"] is True
    assert row["link"] == "https://foo.dev"


@pytest.mark.parametrize("nurl", ["apps.apple.com/app/id1", "me.github.io/proj", "foo.dev"])
def test_no_root_fallback_on_platforms_shared_hosts_or_roots(nurl: str) -> None:
    calls: list[str] = []

    def fetcher(url: str) -> dict[str, Any]:
        calls.append(normalise_url(url))
        return page(nurl, 404)

    assert check.check_web(nurl, fetcher=fetcher)["verdict"] == "dead"
    assert set(calls) == {nurl}


def test_url_variants_order() -> None:
    assert check.url_variants("foo.dev/x", "https://www.foo.dev/x?ref=hn") == [
        "https://www.foo.dev/x?ref=hn", "https://foo.dev/x", "https://www.foo.dev/x",
        "http://foo.dev/x"]
    assert check.url_variants("www.foo.dev") == ["https://www.foo.dev", "http://www.foo.dev"]


def test_bare_domain_404_but_www_live() -> None:
    # phind.com: the bare host serves a 404, www.phind.com is the real site
    def fetcher(url: str) -> dict[str, Any]:
        if "://www." in url:  # fetch_one reports the URL it actually requested
            return {**page("phind.com", 403, title="Just a moment...", final=url), "url": url}
        return {**page("phind.com", 404, title="404: NOT_FOUND"), "url": url}

    row = check.check_web("phind.com", original="https://phind.com", fetcher=fetcher)
    assert row["verdict"] == "live" and row["status"] == 403
    assert row["link"] == "https://www.phind.com"


def test_probe_prefers_http_answer_over_timeouts() -> None:
    def fetcher(url: str) -> dict[str, Any]:
        if url.startswith("http://"):
            return page("foo.dev", 404)
        return page("foo.dev", None, error="TimeoutError: timed out")

    assert check.check_web("foo.dev", fetcher=fetcher)["reason"] == "HTTP 404"


def test_blocked_url_stops_probing() -> None:
    calls: list[str] = []

    def fetcher(url: str) -> dict[str, Any]:
        calls.append(url)
        return page("foo.dev", None, error="BlockedURL: private address 10.0.0.1")

    assert check.check_web("foo.dev", fetcher=fetcher)["verdict"] == "dead"
    assert len(calls) == 1


def _gh(status: int | None, body: bytes = b"", final: str = "") -> Any:
    def get(url: str, headers: Mapping[str, str]) -> Response:
        return Response(status, final or url, {}, body)
    return get


def test_github_project_checks_repo_and_homepage() -> None:
    body = (b'"isArchived":true "stargazerCount":1234 '
            b'<span class="websiteLink__x" title="https://foo.dev">')
    proj = {"id": 1, "key": "github.com/a/b", "nurl": "github.com/a/b"}
    row = check.check_project(proj, gh_get=_gh(200, body, "https://github.com/a/b"),
                              fetcher=lambda u: page(normalise_url(u)))
    assert row["kind"] == "github" and row["verdict"] == "live"
    assert row["archived"] is True and row["stars"] == 1234
    assert row["homepage_link"] == "https://foo.dev"


def test_github_renamed_repo_is_live_with_new_link() -> None:
    proj = {"id": 1, "key": "github.com/a/old", "nurl": "github.com/a/old"}
    row = check.check_project(proj, gh_get=_gh(200, b"", "https://github.com/a/new"),
                              fetcher=lambda u: page(normalise_url(u)))
    assert row["verdict"] == "live" and row["link"] == "https://github.com/a/new"


def test_github_404_is_dead_and_rate_limit_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []
    monkeypatch.setattr(github.time, "sleep", waits.append)
    proj = {"id": 1, "key": "github.com/a/b", "nurl": "github.com/a/b"}
    assert check.check_project(proj, gh_get=_gh(404), fetcher=page)["verdict"] == "dead"
    assert check.check_project(proj, gh_get=_gh(429), fetcher=page)["verdict"] == "retry"
    assert waits == [5.0, 10.0, 20.0]  # backed off before giving up


def test_github_secondary_rate_limit_backs_off_then_succeeds() -> None:
    answers = [Response(403, "u", {"Retry-After": "7"}, b""), Response(403, "u", {}, b""),
               Response(200, "https://github.com/a/b", {}, b'"stargazerCount":3')]
    waits: list[float] = []
    row = github.check_repo("a", "b", get=lambda u, h: answers.pop(0), sleep=waits.append)
    assert row["verdict"] == "live" and row["stars"] == 3
    assert waits == [7.0, 10.0]


def test_github_backoff_ignores_other_statuses() -> None:
    calls: list[str] = []

    def get(url: str, headers: Mapping[str, str]) -> Response:
        calls.append(url)
        return Response(404, url, {"Retry-After": "1"}, b"")

    assert github.get_with_backoff(get, "u", {}, sleep=lambda s: None).status == 404
    assert calls == ["u"]


def test_github_api_mode_with_token() -> None:
    seen: dict[str, Any] = {}

    def get(url: str, headers: Mapping[str, str]) -> Response:
        seen["url"], seen["auth"] = url, headers.get("Authorization")
        return Response(200, url, {}, b'{"html_url": "https://github.com/a/b", "archived": false,'
                                      b' "stargazers_count": 9, "description": "A tool",'
                                      b' "homepage": ""}')

    proj = {"id": 1, "key": "github.com/a/b", "nurl": "github.com/a/b/tree/main"}
    row = check.check_project(proj, token="t0k", gh_get=get, fetcher=page)
    assert seen["url"] == "https://api.github.com/repos/a/b" and seen["auth"] == "Bearer t0k"
    assert row["stars"] == 9 and row["archived"] is False and row["description"] == "A tool"
    assert "t0k" not in str(row)


def _project_files(tmp_path: Path) -> tuple[Path, Path]:
    cands, pts = tmp_path / "c.jsonl", tmp_path / "p.jsonl"
    for i, nurl in ((1, "live.com"), (2, "flaky.com")):
        jsonl.append(cands, {"id": i, "key": nurl, "nurl": nurl, "title": "t"})
        jsonl.append(pts, {"id": i, "score": 300, "descendants": 1, "dead": False,
                           "deleted": False, "error": None})
    return cands, pts


def _back_date(path: Path, hours: float) -> None:
    """Move every check row in ``path`` back in time, as if from an earlier run."""
    rows = list(jsonl.read(path))
    for r in rows:
        when = datetime.fromisoformat(r["checked_at"]) - timedelta(hours=hours)
        r["checked_at"] = when.isoformat(timespec="seconds")
    jsonl.replace_with(path, rows)


def test_run_escalates_no_answer_only_on_runs_a_day_apart(tmp_path: Path) -> None:
    cands, pts = _project_files(tmp_path)
    out = tmp_path / "check.jsonl"

    def fetcher(url: str) -> dict[str, Any]:
        n = normalise_url(url)
        return page(n) if n == "live.com" else page(n, None, error="TimeoutError: timed out")

    first = check.run(cands, pts, out, fetcher=fetcher, workers=1)
    assert first == {"live": 1, "dead": 0, "review": 0, "retry": 1}
    # straight away again (say after being offline): still only one run's evidence
    again = check.run(cands, pts, out, fetcher=fetcher, workers=1)
    assert again == {"live": 0, "dead": 0, "review": 0, "retry": 1}
    _back_date(out, 30)
    third = check.run(cands, pts, out, fetcher=fetcher, workers=1)
    assert third == {"live": 0, "dead": 1, "review": 0, "retry": 0}
    last = check.latest(out)
    assert last[2]["verdict"] == "dead" and "no answer on 2 runs" in last[2]["reason"]
    # nothing left to do until --recheck
    assert sum(check.run(cands, pts, out, fetcher=fetcher, workers=1).values()) == 0
    assert sum(check.run(cands, pts, out, fetcher=fetcher, workers=1,
                         recheck=True).values()) == 2


def test_dns_failure_escalates_like_no_answer() -> None:
    now = datetime(2026, 12, 2, tzinfo=UTC)
    row = {"verdict": "retry", "status": None, "reason": "DNS failure",
           "checked_at": now.isoformat()}
    prev = {**row, "checked_at": (now - timedelta(days=1)).isoformat()}
    assert check.escalate(row, [prev])["verdict"] == "dead"
    assert check.escalate(row, [{**prev, "status": 200, "verdict": "live"}])["verdict"] == "retry"


def test_changed_url_is_checked_again(tmp_path: Path) -> None:
    cands, pts = _project_files(tmp_path)
    out = tmp_path / "check.jsonl"
    fetcher = by_nurl({"live.com": page("live.com"), "flaky.com": page("flaky.com"),
                       "moved.com": page("moved.com")})
    check.run(cands, pts, out, fetcher=fetcher, workers=1)
    rows = [{**c, "nurl": "moved.com", "key": "moved.com"} if c["id"] == 2 else c
            for c in jsonl.read(cands)]
    jsonl.replace_with(cands, rows)
    assert sum(check.run(cands, pts, out, fetcher=fetcher, workers=1).values()) == 1
    assert check.latest(out)[2]["nurl"] == "moved.com"


def test_unexpected_error_becomes_a_retry_row(tmp_path: Path) -> None:
    cands, pts = _project_files(tmp_path)
    out = tmp_path / "check.jsonl"

    def fetcher(url: str) -> dict[str, Any]:
        if "flaky" in url:
            raise KeyError("boom")
        return page(normalise_url(url))

    assert check.run(cands, pts, out, fetcher=fetcher, workers=1) == \
        {"live": 1, "dead": 0, "review": 0, "retry": 1}
    assert check.latest(out)[2]["kind"] == "error"


def test_redirected_flag_only_for_cross_site_redirects() -> None:
    moved = check.check_web("foo.dev", fetcher=lambda u: page("foo.dev", final="https://new.io/"))
    odd = check.check_web("foo.dev", fetcher=lambda u: page("foo.dev", 401))
    assert moved["redirected"] is True and odd["verdict"] == "review"
    assert odd["redirected"] is False


def test_github_private_or_legal_block_is_dead() -> None:
    proj = {"id": 1, "key": "github.com/a/b", "nurl": "github.com/a/b"}

    def private(url: str, headers: Mapping[str, str]) -> Response:
        return Response(200, url, {}, b'{"private": true, "html_url": "https://github.com/a/b"}')

    assert check.check_project(proj, token="t", gh_get=private, fetcher=page)["verdict"] == "dead"
    assert check.check_project(proj, gh_get=_gh(451), fetcher=page)["verdict"] == "dead"


def test_github_token_is_not_forwarded_on_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    from hnlearn.showhn import github

    seen: dict[str, Any] = {}

    class FakeOpener:
        def open(self, req: Any, timeout: float) -> Any:
            seen["redirected"] = dict(req.headers)
            seen["unredirected"] = dict(req.unredirected_hdrs)
            raise OSError("stop here")

    monkeypatch.setattr(github, "_OPENER", FakeOpener())
    resp = github.http_get("https://api.github.com/repos/a/b", {"Authorization": "Bearer t"})
    assert resp.status is None and resp.error.startswith("OSError")
    assert "Authorization" not in seen["redirected"]
    assert seen["unredirected"]["Authorization"] == "Bearer t"


@pytest.mark.parametrize(("newurl", "keeps"), [
    ("https://api.github.com/repositories/42", True),  # a renamed repo
    ("https://evil.example/steal", False),
    ("http://api.github.com/repositories/42", False),
    ("https://api.github.com.evil.example/x", False),
])
def test_token_follows_redirects_only_within_the_api(newurl: str, keeps: bool) -> None:
    import io
    import urllib.request

    from hnlearn.showhn import github

    req = urllib.request.Request("https://api.github.com/repos/a/old")
    req.add_unredirected_header("Authorization", "Bearer t")
    new = github._ApiRedirect().redirect_request(req, io.BytesIO(), 301, "Moved", {}, newurl)
    assert new is not None
    assert (new.unredirected_hdrs.get("Authorization") == "Bearer t") is keeps
    assert "Authorization" not in new.headers


@pytest.mark.parametrize(("title", "desc", "hijacked"), [
    ("Andaraslot : Platform Game Online Mobile Situs Slot Depo 10k", None, True),
    ("SLOT GACOR", None, True),
    ("Jackpot Jill - Official Casino | Australia", None, True),
    ("Вавада казино онлайн", None, True),
    ("Soi Kèo Nhà Cái 5", None, True),
    ("share&solo", "toys, sex positions and tips we love", True),
    # innocent uses of the same words
    ("Site Spy", "Point at the price, the slot, the headline", False),
    ("Bet on Postgres", "Why we bet the company on SQL", False),
    ("Toto: a TOML parser", None, False),
])
def test_hijacked_domain_is_dead(title: str, desc: str | None, hijacked: bool) -> None:
    p = page("foo.dev", title=title, desc=desc)
    assert check.is_hijacked(p) is hijacked
    assert check.web_verdict(p)[0] == ("dead" if hijacked else "live")


def test_hijacked_redirect_target_is_dead() -> None:
    p = page("trennd.co", final="https://andaraslotegg.com/", title="Andaraslot: Situs Slot 4D")
    assert check.web_verdict(p) == ("dead", None, check.HIJACKED)


@pytest.mark.parametrize(("nurl", "final", "hn_title", "page_title", "ok"), [
    ("formspree.com", "https://formspree.io/", "Show HN: Formspree", "Formspree", True),
    ("beeperhq.com", "https://www.beeper.com/?hn", "Show HN: Beeper", "Beeper", True),
    ("realless.glitch.me", "https://monolesan.com/realless/", "Show HN: Realless", "x", True),
    ("diahook.com", "https://www.svix.com/?r=hn", "Show HN: Diahook – Webhooks as a service",
     "Webhooks as a Service – Secure and Enterprise Ready", True),
    ("storycreatorapp.com", "https://inbacviet.com.vn/", "Show HN: Story Creator",
     "Công ty in ấn tại Hà Nội", False),
    ("hnleaderboard.com", "https://dangerzonecomics.org/", "Show HN: HN Leaderboard",
     "dangerzonecomics", False),
    ("coscreen.co", "https://www.datadoghq.com/", "Show HN: CoScreen – multi-user screen sharing",
     "Cloud Monitoring as a Service | Datadog", False),
])
def test_related_redirect(nurl: str, final: str, hn_title: str, page_title: str,
                          ok: bool) -> None:
    assert check.related_redirect(nurl, final, hn_title, page_title) is ok


def test_unrelated_redirect_makes_project_dead() -> None:
    proj = {"id": 1, "key": "storycreatorapp.com", "nurl": "storycreatorapp.com",
            "url": "https://storycreatorapp.com", "title": "Show HN: Story Creator"}
    fetcher = by_nurl({"storycreatorapp.com": page("storycreatorapp.com",
                                                   final="https://inbacviet.com.vn/",
                                                   title="Công ty in ấn tại Hà Nội")})
    row = check.check_project(proj, fetcher=fetcher)
    assert row["verdict"] == "dead" and row["reason"] == check.UNRELATED
    related = {**proj, "title": "Show HN: Story Creator – make stories"}
    fetcher = by_nurl({"storycreatorapp.com": page("storycreatorapp.com",
                                                   final="https://storycreator.io/")})
    assert check.check_project(related, fetcher=fetcher)["verdict"] == "review"


@pytest.mark.parametrize(("p", "reason"), [
    (page("hilapeleg.io", final="https://m.betcio743.com/2014/06/01/hackernews",
          title="Just a moment..."), check.HIJACKED),
    (page("tilde.run", final="https://lakefs.io/blog/we-recently-shut-down-tilde-run",
          title="We recently shut down tilde.run."), check.SHUT_DOWN),
    (page("corporate.watch", final="https://expireddomains.com/domain/corporate.watch",
          snippet="x " * 600), "parked domain"),
    (page("myth.io", final="https://www.myth.io:443/",
          title="Registered & Protected by MarkMonitor"), "parked domain"),
])
def test_dead_page_kinds(p: dict[str, Any], reason: str) -> None:
    assert check.web_verdict(p) == ("dead", None, reason)


@pytest.mark.parametrize(("nurl", "final", "hn_title", "page_title"), [
    # the old path or name copied into the spam URL does not make it related
    ("rysolv.com/issues", "https://mashrecords-voyage.com/issues", "Show HN: Rysolv – issues",
     "301 Moved Permanently"),
    ("commento.io", "https://d6.rynshield.com/?i=7cc5&ref=commento.io",
     "Show HN: Commento – privacy-focused comments", "Security Check - RynGuard"),
])
def test_copied_path_or_query_is_not_related(nurl: str, final: str, hn_title: str,
                                             page_title: str) -> None:
    assert check.related_redirect(nurl, final, hn_title, page_title) is False


def test_old_name_in_new_path_is_related() -> None:
    assert check.related_redirect("edgedb.com/blog/edgedb-1-0",
                                  "https://www.geldata.com/blog/edgedb-1-0",
                                  "Show HN: x", "EdgeDB 1.0 | Gel Blog")


def test_twitter_to_x_is_related() -> None:
    assert check.related_redirect("twitter.com/a/status/1", "https://x.com/a/status/1",
                                  "Show HN: thing", "Post / X")
