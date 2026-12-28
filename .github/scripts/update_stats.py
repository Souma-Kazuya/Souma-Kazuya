#!/usr/bin/env python3
"""Fetch GitHub commit & streak stats via GraphQL and update README.md."""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

GRAPHQL_ENDPOINT = "https://api.github.com/graphql"
START_MARKER = "<!-- GITHUB-STATS:START -->"
END_MARKER = "<!-- GITHUB-STATS:END -->"
MARKER_PATTERN = re.compile(
    rf"{re.escape(START_MARKER)}.*?{re.escape(END_MARKER)}",
    re.DOTALL,
)

USER_META_QUERY = """
query($login: String!) {
  user(login: $login) {
    createdAt
  }
}
"""


def graphql_request(
    query: str,
    variables: dict[str, object],
    token: str,
    endpoint: str = GRAPHQL_ENDPOINT,
) -> dict[str, object]:
    """Execute a GitHub GraphQL request and return the parsed `data` object."""
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/vnd.github+json",
            "User-Agent": "readme-stats-updater",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub GraphQL HTTP {exc.code}: {detail}") from exc

    if body.get("errors"):
        raise RuntimeError(f"GitHub GraphQL error: {body['errors']}")
    return body["data"]


def build_yearly_contributions_query(years: list[int], now_utc: datetime) -> str:
    """Build a batched GraphQL query for `contributionsCollection` across `years`."""
    aliases: list[str] = []
    for year in years:
        start = f"{year}-01-01T00:00:00Z"
        if year == now_utc.year:
            end = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        else:
            end = f"{year}-12-31T23:59:59Z"
        aliases.append(
            f'y{year}: contributionsCollection(from: "{start}", to: "{end}") {{\n'
            "      totalCommitContributions\n"
            "      restrictedContributionsCount\n"
            "      contributionCalendar {\n"
            "        weeks {\n"
            "          contributionDays {\n"
            "            date\n"
            "            contributionCount\n"
            "          }\n"
            "        }\n"
            "      }\n"
            "    }"
        )
    joined = "\n    ".join(aliases)
    return f"""
query($login: String!) {{
  user(login: $login) {{
    {joined}
  }}
}}
"""


def fetch_github_stats(
    username: str,
    token: str,
    now_utc: datetime | None = None,
    requester=graphql_request,
) -> tuple[int, int]:
    """Return `(current_streak_days, total_commits)` for `username` across all years."""
    now = now_utc or datetime.now(timezone.utc)
    meta = requester(USER_META_QUERY, {"login": username}, token)
    user = meta.get("user")
    if not user:
        raise RuntimeError(f"GitHub user '{username}' not found")

    created_year = datetime.fromisoformat(
        user["createdAt"].replace("Z", "+00:00")
    ).year
    years = list(range(created_year, now.year + 1))

    total_commits = 0
    daily_counts: dict[date, int] = {}

    # Query in chunks of 5 years to stay well within GraphQL node limits.
    for i in range(0, len(years), 5):
        chunk = years[i : i + 5]
        query = build_yearly_contributions_query(chunk, now)
        data = requester(query, {"login": username}, token)
        user_data = data["user"]
        for year in chunk:
            collection = user_data[f"y{year}"]
            total_commits += int(collection["totalCommitContributions"])
            total_commits += int(collection.get("restrictedContributionsCount") or 0)
            for week in collection["contributionCalendar"]["weeks"]:
                for day in week["contributionDays"]:
                    day_date = date.fromisoformat(day["date"])
                    if day_date.year != year:
                        continue
                    count = int(day["contributionCount"])
                    daily_counts[day_date] = max(daily_counts.get(day_date, 0), count)

    current_streak = calculate_current_streak(daily_counts, now.date())
    return current_streak, total_commits


def calculate_current_streak(daily_counts: dict[date, int], today: date) -> int:
    """Compute current consecutive-day contribution streak ending today or yesterday."""
    cursor = today
    if daily_counts.get(cursor, 0) == 0:
        yesterday = today - timedelta(days=1)
        if daily_counts.get(yesterday, 0) == 0:
            return 0
        cursor = yesterday

    streak = 0
    while daily_counts.get(cursor, 0) > 0:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def _shields_segment(text: str) -> str:
    """Escape a text segment for a Shields.io static badge path."""
    escaped = text.replace("-", "--").replace("_", "__").replace(" ", "_")
    return urllib.parse.quote(escaped, safe="_-")


def render_stats_block(
    username: str,
    current_streak: int,
    total_commits: int,
) -> str:
    """Render the HTML/Markdown badge block inserted between README markers."""
    unit = "day" if current_streak == 1 else "days"
    streak_text = f"{current_streak:,} {unit}"
    commits_text = f"{total_commits:,}"

    streak_badge = (
        f"https://img.shields.io/badge/Current_Streak-"
        f"{_shields_segment(streak_text)}-ff6b35"
        "?style=for-the-badge&logo=github&logoColor=white"
    )
    commits_badge = (
        f"https://img.shields.io/badge/Total_Commits-"
        f"{_shields_segment(commits_text)}-2ea44f"
        "?style=for-the-badge&logo=git&logoColor=white"
    )

    profile_url = f"https://github.com/{username}"
    return (
        f"{START_MARKER}\n"
        '<p align="center">\n'
        f'  <a href="{profile_url}">\n'
        f'    <img src="{streak_badge}" alt="Current Streak: {streak_text}" />\n'
        "  </a>\n"
        f'  <a href="{profile_url}">\n'
        f'    <img src="{commits_badge}" alt="Total Commits: {commits_text}" />\n'
        "  </a>\n"
        "</p>\n"
        f"{END_MARKER}"
    )


def update_readme_content(
    readme_text: str,
    username: str,
    current_streak: int,
    total_commits: int,
) -> str:
    """Replace the marker-bounded stats block in `readme_text`."""
    if not MARKER_PATTERN.search(readme_text):
        raise ValueError(
            f"Could not find {START_MARKER} ... {END_MARKER} markers in README.md"
        )
    replacement = render_stats_block(username, current_streak, total_commits)
    return MARKER_PATTERN.sub(lambda _: replacement, readme_text, count=1)


def main() -> int:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        print("Error: GITHUB_TOKEN or GH_TOKEN environment variable is required.", file=sys.stderr)
        return 1

    username = os.environ.get("GITHUB_USERNAME") or os.environ.get("GITHUB_REPOSITORY_OWNER")
    if not username:
        print("Error: GITHUB_USERNAME environment variable is required.", file=sys.stderr)
        return 1

    readme_path = Path(os.environ.get("README_PATH", "README.md"))
    readme_text = readme_path.read_text(encoding="utf-8")

    current_streak, total_commits = fetch_github_stats(username, token)
    updated_text = update_readme_content(
        readme_text, username, current_streak, total_commits
    )

    if updated_text != readme_text:
        readme_path.write_text(updated_text, encoding="utf-8")
        print(
            f"Updated {readme_path}: current_streak={current_streak}, total_commits={total_commits}"
        )
    else:
        print(
            f"No changes to {readme_path}: current_streak={current_streak}, total_commits={total_commits}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
