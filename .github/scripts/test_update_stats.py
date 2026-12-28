#!/usr/bin/env python3
"""Unit tests for .github/scripts/update_stats.py."""

from __future__ import annotations

import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update_stats


class TestCalculateCurrentStreak(unittest.TestCase):
    def test_streak_active_today(self) -> None:
        counts = {
            date(2026, 12, 26): 2,
            date(2026, 12, 27): 1,
            date(2026, 12, 28): 4,
        }
        self.assertEqual(
            update_stats.calculate_current_streak(counts, date(2026, 12, 28)), 3
        )

    def test_streak_alive_from_yesterday_when_today_is_zero(self) -> None:
        counts = {
            date(2026, 12, 25): 1,
            date(2026, 12, 26): 3,
            date(2026, 12, 27): 2,
        }
        self.assertEqual(
            update_stats.calculate_current_streak(counts, date(2026, 12, 28)), 3
        )

    def test_streak_broken_when_yesterday_and_today_are_zero(self) -> None:
        counts = {
            date(2026, 12, 25): 5,
            date(2026, 12, 26): 2,
        }
        self.assertEqual(
            update_stats.calculate_current_streak(counts, date(2026, 12, 28)), 0
        )

    def test_streak_spans_year_boundary(self) -> None:
        counts = {
            date(2025, 12, 30): 1,
            date(2025, 12, 31): 2,
            date(2026, 1, 1): 1,
            date(2026, 1, 2): 3,
        }
        self.assertEqual(
            update_stats.calculate_current_streak(counts, date(2026, 1, 2)), 4
        )


class TestFetchAndRender(unittest.TestCase):
    def test_fetch_github_stats_aggregates_all_years_and_ignores_padding(self) -> None:
        now = datetime(2026, 1, 2, 12, 0, tzinfo=timezone.utc)

        def fake_requester(query: str, variables: dict, token: str) -> dict:
            if "createdAt" in query:
                return {"user": {"createdAt": "2025-06-01T00:00:00Z"}}
            return {
                "user": {
                    "y2025": {
                        "totalCommitContributions": 120,
                        "restrictedContributionsCount": 10,
                        "contributionCalendar": {
                            "weeks": [
                                {
                                    "contributionDays": [
                                        {"date": "2025-12-30", "contributionCount": 2},
                                        {"date": "2025-12-31", "contributionCount": 1},
                                        # Padding day in 2026 reported as 0 in 2025's window
                                        {"date": "2026-01-01", "contributionCount": 0},
                                    ]
                                }
                            ]
                        },
                    },
                    "y2026": {
                        "totalCommitContributions": 15,
                        "restrictedContributionsCount": 0,
                        "contributionCalendar": {
                            "weeks": [
                                {
                                    "contributionDays": [
                                        # Padding day in 2025 reported as 0 in 2026's window
                                        {"date": "2025-12-31", "contributionCount": 0},
                                        {"date": "2026-01-01", "contributionCount": 3},
                                        {"date": "2026-01-02", "contributionCount": 1},
                                    ]
                                }
                            ]
                        },
                    },
                }
            }

        streak, commits = update_stats.fetch_github_stats(
            "Souma-Kazuya", "fake-token", now_utc=now, requester=fake_requester
        )
        self.assertEqual(streak, 4)
        self.assertEqual(commits, 145)

    def test_update_readme_content_replaces_only_marker_block(self) -> None:
        sample = (
            "# Title\n"
            "<!-- GITHUB-STATS:START -->\nold content\n<!-- GITHUB-STATS:END -->\n"
            "Footer\n"
        )
        updated = update_stats.update_readme_content(sample, "Souma-Kazuya", 1, 1234)
        self.assertIn("Current_Streak-1_day-ff6b35", updated)
        self.assertIn("Total_Commits-1%2C234-2ea44f", updated)
        self.assertIn("alt=\"Current Streak: 1 day\"", updated)
        self.assertIn("alt=\"Total Commits: 1,234\"", updated)
        self.assertTrue(updated.startswith("# Title\n"))
        self.assertTrue(updated.endswith("\nFooter\n"))

    def test_update_readme_raises_when_markers_missing(self) -> None:
        with self.assertRaises(ValueError):
            update_stats.update_readme_content("# No markers", "Souma-Kazuya", 5, 10)


if __name__ == "__main__":
    unittest.main()
