"""Show HN stages for ``python -I -m hnlearn showhn-<stage>``."""

from __future__ import annotations

import argparse
from collections.abc import Callable

from hnlearn import config as base
from hnlearn.showhn import assemble, candidates, check, config, label, points, site

C = config


def _fmt(stats: dict[str, int]) -> str:
    return ", ".join(f"{k}={v:,}" for k, v in stats.items())


def _candidates(args: argparse.Namespace) -> None:
    n = candidates.mine(base.DB_PATH, C.CANDIDATES_PATH, limit=args.limit)
    print(f"{n:,} candidates -> {C.CANDIDATES_PATH}")


def _points(args: argparse.Namespace) -> None:
    n = points.run(C.CANDIDATES_PATH, C.POINTS_PATH, limit=args.limit)
    kept = len(points.selected(C.CANDIDATES_PATH, C.POINTS_PATH))
    print(f"fetched {n:,} -> {C.POINTS_PATH}; {kept:,} projects with {C.MIN_POINTS}+ points")


def _check(args: argparse.Namespace) -> None:
    stats = check.run(C.CANDIDATES_PATH, C.POINTS_PATH, C.CHECK_PATH, limit=args.limit,
                      recheck=args.recheck)
    print(_fmt(stats), f"-> {C.CHECK_PATH}")


def _classify(args: argparse.Namespace) -> None:
    stats = label.run(label.classify_one, C.CANDIDATES_PATH, C.POINTS_PATH, C.CHECK_PATH,
                      C.CLEF_PATH, limit=args.limit)
    print(_fmt(stats), f"-> {C.CLEF_PATH}")


def _describe(args: argparse.Namespace) -> None:
    stats = label.run(label.describe_one, C.CANDIDATES_PATH, C.POINTS_PATH, C.CHECK_PATH,
                      C.BLURBS_PATH, limit=args.limit)
    print(_fmt(stats), f"-> {C.BLURBS_PATH}")


def _assemble(_: argparse.Namespace) -> None:
    stats = assemble.run(C.CANDIDATES_PATH, C.POINTS_PATH, C.CHECK_PATH, C.CLEF_PATH,
                         C.BLURBS_PATH, C.PROJECTS_PATH)
    print(_fmt(stats), f"-> {C.PROJECTS_PATH}")


def _site(args: argparse.Namespace) -> None:
    out = args.out or C.SITE_DIR
    print(_fmt(site.render(C.PROJECTS_PATH, out)), f"-> {out}/")


STAGES: dict[str, Callable[[argparse.Namespace], None]] = {
    "showhn-candidates": _candidates,
    "showhn-points": _points,
    "showhn-check": _check,
    "showhn-classify": _classify,
    "showhn-describe": _describe,
    "showhn-assemble": _assemble,
    "showhn-site": _site,
}
