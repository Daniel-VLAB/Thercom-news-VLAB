from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from Logic import (
    ARCHIVE_DAYS,
    curate_articles,
    fetch_news,
    reorganize_archive_by_day,
)
from Render import render_page

DATA_DIR = Path("data")
DIST_DIR = Path("dist")
ARCHIVE_PATH = DATA_DIR / "archive.json"
INDEX_PATH = DIST_DIR / "index.html"


def main() -> None:
    now_utc = datetime.now(timezone.utc)
    today_str = now_utc.strftime("%Y-%m-%d")
    generated_at_str = now_utc.strftime("%Y-%m-%d %H:%M UTC")

    # Fetch current-day candidates only and curate with Gemini
    candidates, date_by_norm_url = fetch_news(only_today=True)
    today_curated = curate_articles(candidates, date_by_norm_url, edition_date=today_str)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    # Retroactively reorganize archive.json by published_date (newest day first)
    archive_by_day = reorganize_archive_by_day(
        archive_path=str(ARCHIVE_PATH),
        new_articles=today_curated,
        keep_days=ARCHIVE_DAYS,
    )

    latest_today = archive_by_day.get(today_str, [])
    archive_older = [
        article
        for day, items in archive_by_day.items()
        if day != today_str
        for article in items
    ]

    html_out = render_page(
        latest_articles=latest_today,
        archive_articles=archive_older,
        today_str=today_str,
        generated_at_str=generated_at_str,
    )
    INDEX_PATH.write_text(html_out, encoding="utf-8")


if __name__ == "__main__":
    main()
