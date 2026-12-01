"""Paths, thresholds and lists for the Show HN section. Edit here, not in the stages."""

from datetime import UTC, datetime
from pathlib import Path

from hnlearn import config as base

SITE_NAME = "Show HN 精选"
SITE_TAGLINE = "Hacker News 上评价最高、至今仍在线的 Show HN 项目"

DATA_DIR = base.DATA_DIR / "showhn"
CANDIDATES_PATH = DATA_DIR / "candidates.jsonl"
POINTS_PATH = DATA_DIR / "points.jsonl"
CHECK_PATH = DATA_DIR / "check.jsonl"
CLEF_PATH = DATA_DIR / "clef.jsonl"
BLURBS_PATH = DATA_DIR / "blurbs.jsonl"
PROJECTS_PATH = DATA_DIR / "projects.json"
# published beside site/hn and site/reddit; stages run from hn/
SITE_DIR = Path("../site/showhn")

# candidates: a loose pre-filter on the dataset; the real cut uses refetched points
TITLE_REGEX = r"(?i)^\s*show\s*hn\b"
PRE_MIN_SCORE = 150
PRE_MIN_COMMENTS = 40
# months where the dataset's story scores are stale (average about 2), so only the
# recomputed comment count can admit a post. 2021-25 check: of 1,209 posts with 200+
# points, 2 had fewer than 20 comments.
STALE_WINDOWS = (("2022-12-01", "2024-01-01"), ("2026-01-01", None))
STALE_MIN_COMMENTS = 20
DATASET_END = "2026-08-21"
TEXT_CHARS = 1500

# points
HN_ITEM_API = "https://hacker-news.firebaseio.com/v0/item/{id}.json"
MIN_POINTS = 200
POINTS_WORKERS = 8
POINTS_TIMEOUT_S = 15

# check
CHECK_WORKERS = 8
GITHUB_API = "https://api.github.com/repos/{owner}/{repo}"
GITHUB_MAX_BYTES = 1_500_000
GITHUB_RETRIES = 3  # retries after a rate-limited (403/429) answer
GITHUB_BACKOFF_S = 5.0  # first wait without Retry-After; doubles each retry
GITHUB_BACKOFF_MAX_S = 60.0
# no answer on this many separate runs in a row means the site is gone
NO_ANSWER_RUNS_DEAD = 2
NO_ANSWER_MIN_GAP_H = 20
DEAD_STATUSES = frozenset({404, 410})
PARKED_HOSTS = ("hugedomains.com", "sedo.com", "dan.com", "afternic.com", "parkingcrew.net",
                "bodis.com", "undeveloped.com", "atom.com", "squadhelp.com", "sav.com",
                "domainmarket.com", "buydomains.com", "above.com", "uniregistry.com",
                "expireddomains.com", "brannans.com")
PARKED_PHRASES = ("domain is for sale", "domain may be for sale", "domain for sale",
                  "buy this domain", "this domain has expired", "domain has expired",
                  "is parked free", "parked domain", "domain parking", "this domain is parked",
                  "renew this domain", "the domain name is for sale",
                  "make an offer on this domain", "hugedomains", "sedo domain",
                  # a parking template: "offers visitors information about topics such as"
                  "information about topics such as", "informatie over onderwerpen zoals",
                  "registered & protected by markmonitor")
SOFT_404_TITLES = ("404", "page not found", "not found", "site not found", "repository not found",
                   "there isn't a github pages site here", "no such app", "deployment not found",
                   "project not found")
# a 404 deep link on these hosts is not retried at the site root: the root is someone else's
# page (a platform or a shared host), not the project's
PLATFORM_HOSTS = ("apps.apple.com", "itunes.apple.com", "play.google.com", "chrome.google.com",
                  "chromewebstore.google.com", "addons.mozilla.org", "marketplace.visualstudio.com",
                  "medium.com", "youtube.com", "youtu.be", "twitter.com", "x.com", "reddit.com",
                  "producthunt.com", "npmjs.com", "pypi.org", "crates.io", "gitlab.com",
                  "bitbucket.org", "gist.github.com", "github.com", "docs.google.com",
                  "sites.google.com", "dropbox.com", "drive.google.com", "notion.site",
                  "itch.io", "kickstarter.com", "indiegogo.com", "codepen.io", "jsfiddle.net",
                  "observablehq.com", "huggingface.co", "kaggle.com", "colab.research.google.com",
                  "substack.com", "dev.to", "news.ycombinator.com")
SHARED_HOST_SUFFIXES = (".github.io", ".gitlab.io", ".netlify.app", ".netlify.com", ".vercel.app",
                        ".herokuapp.com", ".pages.dev", ".glitch.me", ".blogspot.com",
                        ".wordpress.com", ".substack.com", ".itch.io", ".notion.site",
                        ".surge.sh", ".firebaseapp.com", ".web.app", ".repl.co", ".fly.dev",
                        ".onrender.com", ".bitbucket.io", ".neocities.org", ".tumblr.com")
# a lapsed domain bought by a gambling or spam site: matched on the page title and
# description only (a body can say "time slot" or "bet" innocently)
SPAM_TITLE = (r"(?i)\b(slot\s?\d+|slots? online|slot\s?gacor|casinos?|toto\s?\d+|togel|gacor"
              r"|judi|bandar|sbobet|maxwin|nhà cái|kèo|situs|betting|bet\d+|\w*bet\d+|poker online"
              r"|porn|hentai|xxx|escorts?|sex (toys|positions))\b"
              r"|สล็อต|казино")
# gambling hosts that numbered mirrors use: m.betcio743.com, tg88slot99.net
SPAM_HOST = r"(bet|slot|toto|togel|casino)[a-z]*\d{2,}"
SHUTDOWN_PHRASES = ("we shut down", "recently shut down", "has shut down", "is shutting down",
                    "has been shut down", "has been discontinued", "is no longer available",
                    "has been sunset")
# well-known site moves whose names share nothing
HOST_MOVES = {"twitter.com": "x.com", "mobile.twitter.com": "x.com"}
# words too common to show that a redirect target is the same project
REDIRECT_STOPWORDS = frozenset((
    "www", "http", "https", "html", "index", "home", "about", "blog", "posts", "post", "status",
    "github", "gitlab", "glitch", "vercel", "netlify", "herokuapp", "pages", "apps", "store",
    "online", "free", "best", "tool", "tools", "your", "with", "from", "that", "this", "made",
    "show", "built", "simple", "open", "source", "website", "site", "game", "games", "make",
    "build", "create", "using", "app", "api", "the", "and", "for", "official", "platform",
    "info", "tech", "space", "cloud", "page", "just", "moment", "login", "welcome"))
DNS_ERRORS = ("nodename nor servname", "name or service not known", "no address associated",
              "getaddrinfo failed", "errno -2]", "errno -5]", "errno 8]", "errno 11001]")

# models
CLEF_MODEL = base.CLEF_MODEL
BLURB_MODEL = base.BLURB_MODEL
BLURB_MAX_CHARS = 90


def epoch(day: str) -> int:
    """Seconds since 1970 for a UTC date string."""
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp())
