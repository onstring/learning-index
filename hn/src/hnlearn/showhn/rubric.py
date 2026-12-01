"""Show HN rubric: the category question for clef-flash and the Chinese blurb prompt."""

from __future__ import annotations

import re
from typing import Any

from hnlearn import text
from hnlearn.showhn import config

# order matters for clef ties: most common first
CATEGORIES: dict[str, str] = {
    "dev_tools": "developer tools: editors, command line tools, debuggers, testing, build tools, "
                 "code libraries and frameworks, APIs and SDKs for programmers",
    "web": "web development: web frameworks, front-end and CSS libraries, browser extensions, "
           "website builders, web APIs",
    "ai_ml": "AI and machine learning: models, LLM apps and agents, ML tooling, computer vision, "
             "speech",
    "productivity": "productivity apps: notes, writing, tasks, calendars, email, reading, "
                    "communication, personal knowledge tools",
    "data": "data and databases: databases, SQL, data pipelines, analytics, spreadsheets, "
            "dashboards, charts",
    "infra": "infrastructure and DevOps: hosting, cloud, deployment, containers, self-hosting, "
             "networking, monitoring",
    "systems": "systems and low level: operating systems, emulators, file systems, terminals, "
               "performance, shells",
    "languages": "programming languages and compilers: new languages, interpreters, compilers, "
                 "type systems, language tooling",
    "security": "security and privacy: encryption, authentication, password managers, VPNs, "
                "privacy tools, security scanners",
    "design": "design and media: graphics, drawing, photo, video, audio and music creation, "
              "fonts, design tools, 3D",
    "games": "games and fun: games, game engines, puzzles, toys, interactive art, playful hacks",
    "science_edu": "science and learning: education platforms, courses, maths, science, "
                   "research tools, maps, visual explanations",
    "hardware": "hardware and embedded: electronics, microcontrollers, robots, keyboards, "
                "3D printing, IoT, physical devices",
    "business": "business and finance: SaaS for companies, startups, marketing, sales, e-commerce, "
                "personal finance, jobs, legal",
    "other": "none of the above",
}

CATEGORY_LABELS: dict[str, str] = {
    "dev_tools": "开发者工具", "web": "Web 开发", "ai_ml": "AI 与机器学习",
    "productivity": "效率工具", "data": "数据与数据库", "infra": "基础设施与运维",
    "systems": "系统与底层", "languages": "编程语言与编译器", "security": "安全与隐私",
    "design": "设计与创意", "games": "游戏与娱乐", "science_edu": "科学与教育",
    "hardware": "硬件与嵌入式", "business": "商业与金融", "other": "其他",
}

_PREFIX = re.compile(config.TITLE_REGEX + r"\s*[:\-–—]?\s*")
_SPLIT = re.compile(r"\s+[-–—|]\s+|:\s+|,\s+")
_CJK = re.compile(r"[一-鿿]")


def clef_questions() -> dict[str, dict[str, Any]]:
    return {"category": {"type": "choice",
                         "instructions": "Main category of the project shown in this Show HN post.",
                         "criteria": dict(CATEGORIES)}}


def strip_prefix(title: str) -> str:
    """The title without its "Show HN:" prefix."""
    return _PREFIX.sub("", title, count=1).strip() or title


def fallback_name(title: str) -> str:
    """Project name guessed from the title: the part before the first separator."""
    rest = strip_prefix(title)
    return text.truncate(_SPLIT.split(rest, maxsplit=1)[0].strip() or rest, 80)


def state_text(proj: dict[str, Any], chk: dict[str, Any] | None) -> str:
    """Context for one project, identical for clef and for the blurb model."""
    lines = [f"Show HN post title: {proj['title']}", f"Project URL: {proj['url']}",
             f"Posted {proj['date']}, {proj['points']} points, {proj['comments']} comments."]
    if proj.get("text"):
        lines.append(f"Post text: {text.truncate(proj['text'], 1000)}")
    chk = chk or {}
    if chk.get("kind") == "github":
        if chk.get("description"):
            lines.append(f"GitHub description: {chk['description']}")
        if chk.get("stars") is not None:
            lines.append(f"GitHub stars: {chk['stars']}")
    elif not text.is_challenge_page(chk.get("title"), chk.get("snippet")):
        for key, label in (("title", "Page title"), ("description", "Page description"),
                           ("snippet", "Page text")):
            if chk.get(key):
                lines.append(f"{label}: {text.truncate(chk[key], 800)}")
    return "\n".join(lines)


def blurb_schema() -> dict[str, Any]:
    return {"type": "object",
            "properties": {"name": {"type": "string"}, "blurb": {"type": "string"}},
            "required": ["name", "blurb"]}


def blurb_system() -> str:
    return (
        "You write catalogue entries for a Chinese-language site that lists notable projects "
        "people showed on Hacker News. You receive the Show HN post, its text and the project "
        "page. Output JSON only.\n"
        "name: the project's own name, as written in the post or on its page (keep the original "
        "language, usually English). No 'Show HN', no tagline. Never invent a brand name; if "
        "the project has no distinct name, or the page title is only a blog or article title, "
        "write a short English label of at most 6 words from the post title instead.\n"
        f"blurb: one or two sentences in Simplified Chinese, at most {config.BLURB_MAX_CHARS} "
        "characters, saying what the project does and who it is for. Neutral and concrete, no "
        "marketing words. Keep product and technical names in their original form. Do not "
        "mention Hacker News, points or comments."
    )


def has_chinese(s: str) -> bool:
    return bool(_CJK.search(s))
