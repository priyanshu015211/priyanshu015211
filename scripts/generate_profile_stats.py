#!/usr/bin/env python3
"""Generate self-hosted GitHub profile statistics SVGs.

Uses only Python's standard library and GitHub's REST + GraphQL APIs.
The workflow token can read public repository/contribution data and write
the generated SVG files back into this profile repository.
"""

from __future__ import annotations

import html
import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

USERNAME = os.environ.get("GITHUB_USERNAME", "priyanshu015211")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
OUTPUT_DIR = Path("profile")
API_BASE = "https://api.github.com"
GRAPHQL_URL = "https://api.github.com/graphql"
API_VERSION = "2022-11-28"

BG = "#0D1117"
CARD = "#3C3840"
CARD_DARK = "#302C34"
PURPLE = "#79668A"
PURPLE_LIGHT = "#B9A8C7"
GOLD = "#F7C55D"
TEXT = "#F7F3EF"
MUTED = "#C6BEC9"
GRID = "#5A515F"

LANG_COLORS = {
    "Python": "#F2C94C", "JavaScript": "#F1E05A", "TypeScript": "#3178C6",
    "Java": "#B07219", "C": "#555555", "C++": "#F34B7D",
    "HTML": "#E34C26", "CSS": "#563D7C", "Jupyter Notebook": "#DA5B0B",
    "Shell": "#89E051", "Go": "#00ADD8", "Rust": "#DEA584",
    "Kotlin": "#A97BFF", "Dart": "#00B4AB", "PHP": "#4F5D95",
}


def request_json(url: str, method: str = "GET", payload=None):
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": API_VERSION,
        "User-Agent": "github-profile-stats-generator",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=45) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub API returned HTTP {exc.code}: {detail[:700]}") from exc
    except URLError as exc:
        raise RuntimeError(f"Could not reach GitHub API: {exc}") from exc


def fetch_user_and_repositories():
    user = request_json(f"{API_BASE}/users/{USERNAME}")
    repos = []
    page = 1
    while True:
        query = urlencode({"type": "owner", "per_page": 100, "page": page, "sort": "updated"})
        batch = request_json(f"{API_BASE}/users/{USERNAME}/repos?{query}")
        if not isinstance(batch, list):
            raise RuntimeError("Unexpected response while listing public repositories.")
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1
        if page > 20:
            raise RuntimeError("Repository pagination exceeded 2,000 repositories; stopping safely.")
    return user, repos


def fetch_contributions():
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=365)
    query = """
    query($login: String!, $from: DateTime!, $to: DateTime!) {
      user(login: $login) {
        contributionsCollection(from: $from, to: $to) {
          totalCommitContributions
          totalIssueContributions
          totalPullRequestContributions
          totalPullRequestReviewContributions
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
                weekday
              }
            }
          }
        }
      }
    }
    """
    variables = {
        "login": USERNAME,
        "from": start.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "to": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
    }
    result = request_json(GRAPHQL_URL, "POST", {"query": query, "variables": variables})
    if result.get("errors"):
        raise RuntimeError("GitHub GraphQL error: " + "; ".join(e.get("message", "Unknown error") for e in result["errors"]))
    user = (result.get("data") or {}).get("user")
    if not user:
        raise RuntimeError(f"GitHub user '{USERNAME}' was not returned by GraphQL.")
    return user["contributionsCollection"]


def fetch_languages(repositories):
    """Aggregate language byte counts across non-fork public repositories."""
    totals = defaultdict(int)
    for repo in repositories:
        if repo.get("fork") or not repo.get("languages_url"):
            continue
        try:
            languages = request_json(repo["languages_url"])
            for language, byte_count in languages.items():
                totals[language] += int(byte_count)
        except Exception as exc:
            # A single archived/deleted/rate-limited repo should not destroy all cards.
            print(f"Warning: could not read languages for {repo.get('full_name')}: {exc}", file=sys.stderr)
            primary = repo.get("language")
            if primary:
                totals[primary] += 1
        time.sleep(0.04)
    return dict(sorted(totals.items(), key=lambda item: item[1], reverse=True))


def svg_start(width, height, title):
    safe_title = html.escape(title)
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">',
        f'<title id="title">{safe_title}</title>',
        f'<desc id="desc">{safe_title} for GitHub user {html.escape(USERNAME)}.</desc>',
        f'<rect width="{width}" height="{height}" rx="18" fill="{BG}"/>',
        f'<rect x="1" y="1" width="{width-2}" height="{height-2}" rx="17" fill="none" stroke="{PURPLE}" stroke-opacity=".85"/>',
    ]


def text(x, y, value, size=16, color=TEXT, weight=400, anchor="start"):
    return f'<text x="{x}" y="{y}" fill="{color}" font-family="Segoe UI,Arial,sans-serif" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">{html.escape(str(value))}</text>'


def write_svg(path: Path, chunks):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(chunks + ["</svg>"]), encoding="utf-8")


def make_stats_svg(user, repos, contributions):
    stars = sum(int(r.get("stargazers_count", 0)) for r in repos)
    forks = sum(int(r.get("forks_count", 0)) for r in repos)
    commits = int(contributions.get("totalCommitContributions", 0))
    prs = int(contributions.get("totalPullRequestContributions", 0))
    issues = int(contributions.get("totalIssueContributions", 0))
    reviews = int(contributions.get("totalPullRequestReviewContributions", 0))
    calendar = contributions["contributionCalendar"]
    items = [
        ("TOTAL STARS", stars, GOLD),
        ("PUBLIC REPOSITORIES", len(repos), PURPLE_LIGHT),
        ("TOTAL FORKS", forks, GOLD),
        ("FOLLOWERS", int(user.get("followers", 0)), PURPLE_LIGHT),
        ("COMMITS · LAST 12 MONTHS", commits, GOLD),
        ("CONTRIBUTIONS · LAST 12 MONTHS", int(calendar.get("totalContributions", 0)), PURPLE_LIGHT),
        ("PULL REQUESTS · LAST 12 MONTHS", prs, GOLD),
        ("ISSUES · LAST 12 MONTHS", issues, PURPLE_LIGHT),
        ("PULL REQUEST REVIEWS · LAST 12 MONTHS", reviews, GOLD),
    ]
    out = svg_start(1000, 365, "GitHub profile statistics")
    out += [
        text(34, 39, "GitHub at a glance", 23, TEXT, 700),
        text(966, 38, "LIVE PUBLIC PROFILE DATA", 11, MUTED, 600, "end"),
        f'<line x1="34" y1="57" x2="966" y2="57" stroke="{GRID}" stroke-opacity=".8"/>',
    ]
    x_positions = [42, 365, 688]
    y_positions = [111, 211, 311]
    for idx, (label, value, accent) in enumerate(items):
        row, col = divmod(idx, 3)
        x = x_positions[col]
        y = y_positions[row]
        out += [
            f'<rect x="{x}" y="{y-31}" width="7" height="58" rx="3.5" fill="{accent}"/>',
            text(x+18, y-7, label, 11, MUTED, 650),
            text(x+18, y+25, f"{value:,}", 27, TEXT, 700),
        ]
    out += [
        f'<line x1="34" y1="346" x2="966" y2="346" stroke="{GRID}" stroke-opacity=".55"/>',
        text(34, 359, "Stars and forks are summed across public repositories · Contribution totals cover the past 365 days", 10, MUTED, 400),
    ]
    return out


def make_languages_svg(languages):
    items = list(languages.items())[:8]
    total = sum(v for _, v in items)
    out = svg_start(1000, 300, "Most used programming languages")
    out += [
        text(34, 39, "Most used languages", 23, TEXT, 700),
        text(966, 38, "ORIGINAL PUBLIC REPOSITORIES", 11, MUTED, 600, "end"),
    ]
    if total <= 0 or not items:
        out += [text(500, 135, "Language data will appear after the first successful workflow run.", 16, MUTED, 400, "middle")]
        return out
    bar_x, bar_y, bar_w, bar_h = 36, 68, 928, 18
    x = bar_x
    for language, amount in items:
        segment = bar_w * amount / total
        out.append(f'<rect x="{x:.1f}" y="{bar_y}" width="{max(1,segment):.1f}" height="{bar_h}" fill="{LANG_COLORS.get(language, PURPLE)}"/>')
        x += segment
    rows_y = [112, 152, 192, 232]
    for i, (language, amount) in enumerate(items):
        col = 0 if i < 4 else 1
        row_index = i if i < 4 else i - 4
        x0 = 40 if col == 0 else 525
        y = rows_y[row_index]
        pct = amount * 100 / total
        color = LANG_COLORS.get(language, PURPLE)
        out += [
            f'<circle cx="{x0+5}" cy="{y-5}" r="5" fill="{color}"/>',
            text(x0+20, y, language, 14, TEXT, 600),
            text(x0+440, y, f"{pct:.1f}%", 13, MUTED, 600, "end"),
        ]
    out += [text(36, 278, "Language share is weighted by GitHub-reported source bytes, excluding forked repositories.", 10, MUTED, 400)]
    return out


def contribution_weeks(contributions):
    return contributions["contributionCalendar"].get("weeks", [])


def level_color(count, maximum):
    if count <= 0:
        return CARD_DARK
    ratio = count / max(1, maximum)
    if ratio <= 0.20:
        return "#594D66"
    if ratio <= 0.45:
        return "#79668A"
    if ratio <= 0.72:
        return "#B09BBC"
    return GOLD


def make_contribution_svg(contributions):
    weeks = contribution_weeks(contributions)
    days = [day for week in weeks for day in week.get("contributionDays", [])]
    max_count = max((int(d.get("contributionCount", 0)) for d in days), default=0)
    total = int(contributions["contributionCalendar"].get("totalContributions", 0))
    commits = int(contributions.get("totalCommitContributions", 0))
    out = svg_start(1000, 250, "GitHub contribution calendar")
    out += [
        text(34, 38, "Contribution activity", 23, TEXT, 700),
        text(966, 38, f"{total:,} contributions · {commits:,} commits in the last 12 months", 12, GOLD, 600, "end"),
    ]
    left, top, cell, gap = 88, 84, 12, 4
    for label, row in [("Mon", 1), ("Wed", 3), ("Fri", 5)]:
        out.append(text(38, top + row * (cell + gap) + 10, label, 10, MUTED, 400))
    month_seen = set()
    for wi, week in enumerate(weeks):
        x = left + wi * (cell + gap)
        for day in week.get("contributionDays", []):
            weekday = int(day.get("weekday", 0))
            y = top + weekday * (cell + gap)
            count = int(day.get("contributionCount", 0))
            date = day.get("date", "")
            out.append(
                f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="3" fill="{level_color(count, max_count)}">'
                f'<title>{html.escape(date)}: {count} contributions</title></rect>'
            )
        first_day = (week.get("contributionDays") or [{}])[0].get("date", "")
        if first_day:
            month_key = first_day[:7]
            if month_key not in month_seen:
                month_seen.add(month_key)
                try:
                    month_label = datetime.strptime(month_key, "%Y-%m").strftime("%b")
                except ValueError:
                    month_label = month_key
                out.append(text(x, 68, month_label, 10, MUTED, 400))
    legend_y = 218
    out.append(text(88, legend_y, "LESS", 10, MUTED, 600))
    for i, color in enumerate([CARD_DARK, "#594D66", "#79668A", "#B09BBC", GOLD]):
        out.append(f'<rect x="{132+i*19}" y="{legend_y-10}" width="12" height="12" rx="3" fill="{color}"/>')
    out.append(text(238, legend_y, "MORE", 10, MUTED, 600))
    out.append(text(966, 238, "Each square represents one day · Public contributions visible to GitHub Actions", 10, MUTED, 400, "end"))
    return out


def make_monthly_svg(contributions):
    monthly = defaultdict(int)
    for day in [d for w in contribution_weeks(contributions) for d in w.get("contributionDays", [])]:
        date = day.get("date", "")
        if len(date) >= 7:
            monthly[date[:7]] += int(day.get("contributionCount", 0))
    keys = sorted(monthly)[-12:]
    values = [monthly[k] for k in keys]
    maximum = max(values, default=0)
    out = svg_start(1000, 285, "Monthly GitHub contribution activity")
    out += [
        text(34, 38, "Monthly contribution trend", 23, TEXT, 700),
        text(966, 38, "PAST 12 MONTHS", 11, MUTED, 600, "end"),
        f'<line x1="56" y1="220" x2="944" y2="220" stroke="{GRID}" stroke-opacity=".8"/>',
    ]
    if not keys:
        out.append(text(500, 140, "Monthly activity will appear after the first workflow run.", 16, MUTED, 400, "middle"))
        return out
    plot_x, plot_y, plot_h, plot_w = 62, 70, 145, 876
    slot = plot_w / len(keys)
    for idx, (key, value) in enumerate(zip(keys, values)):
        height = (value / maximum * plot_h) if maximum else 0
        x = plot_x + idx * slot + (slot - 34) / 2
        y = plot_y + plot_h - height
        fill = GOLD if idx == len(keys) - 1 else PURPLE
        out += [
            f'<rect x="{x:.1f}" y="{y:.1f}" width="34" height="{max(2,height):.1f}" rx="5" fill="{fill}"/>',
            text(x+17, max(62, y-8), f"{value:,}", 10, MUTED, 500, "middle"),
        ]
        try:
            label = datetime.strptime(key, "%Y-%m").strftime("%b")
        except ValueError:
            label = key[5:]
        out.append(text(x+17, 243, label, 11, MUTED, 500, "middle"))
    out.append(text(56, 270, "Monthly totals include public commits, pull requests, issues, and code reviews.", 10, MUTED, 400))
    return out


def main():
    if not TOKEN:
        raise RuntimeError("GITHUB_TOKEN is required. Run through the GitHub Actions workflow.")
    print(f"Fetching public GitHub data for @{USERNAME}...")
    user, repos = fetch_user_and_repositories()
    contributions = fetch_contributions()
    languages = fetch_languages(repos)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    write_svg(OUTPUT_DIR / "github-stats.svg", make_stats_svg(user, repos, contributions))
    write_svg(OUTPUT_DIR / "top-languages.svg", make_languages_svg(languages))
    write_svg(OUTPUT_DIR / "contribution-activity.svg", make_contribution_svg(contributions))
    write_svg(OUTPUT_DIR / "monthly-activity.svg", make_monthly_svg(contributions))

    print(f"Generated four SVGs for @{USERNAME}.")
    print(f"Public repositories: {len(repos)}")
    print(f"Stars: {sum(int(r.get('stargazers_count', 0)) for r in repos)}")
    print(f"Commits in last 365 days: {contributions.get('totalCommitContributions', 0)}")


if __name__ == "__main__":
    main()
