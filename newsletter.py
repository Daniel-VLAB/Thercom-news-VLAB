from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from Logic import (
    ARCHIVE_DAYS,
    curate_articles,
    fetch_news,
    normalize_title,
    normalize_url,
    sort_articles,
)
from Render import render_page

DATA_DIR = Path("data")
DIST_DIR = Path("dist")
ARCHIVE_PATH = DATA_DIR / "archive.json"
INDEX_PATH = DIST_DIR / "index.html"


def _load_existing_archive(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
        if isinstance(data, dict):
            combined: list[dict[str, Any]] = []
            for bucket in ("latest", "archive"):
                if isinstance(data.get(bucket), list):
                    combined.extend(x for x in data[bucket] if isinstance(x, dict))
            return combined
    except Exception:
        pass
    return []


def _item_key(item: dict[str, Any]) -> str:
    norm_u = str(item.get("norm_url") or "") or normalize_url(str(item.get("url") or ""))
    if norm_u:
        return f"u:{norm_u}"
    norm_t = normalize_title(str(item.get("title") or ""))
    return f"t:{norm_t}"


def main() -> None:
    now_utc = datetime.now(timezone.utc)
    today_str = now_utc.strftime("%Y-%m-%d")
    yesterday_str = (now_utc - timedelta(days=1)).strftime("%Y-%m-%d")
    generated_at_str = now_utc.strftime("%Y-%m-%d %H:%M UTC")
    retention_cutoff_str = (now_utc - timedelta(days=ARCHIVE_DAYS)).strftime("%Y-%m-%d")

    candidates, date_by_norm_url = fetch_news()
    today_curated = curate_articles(candidates, date_by_norm_url, edition_date=today_str)

    existing = _load_existing_archive(ARCHIVE_PATH)
    by_key: dict[str, dict[str, Any]] = {}

    for item in existing:
        item_date = str(item.get("date") or yesterday_str)
        if item_date < retention_cutoff_str:
            continue
        copy_item = dict(item)
        copy_item["date"] = item_date
        copy_item.setdefault("published_date", item_date)
        copy_item.setdefault("scope", "national")
        copy_item.setdefault("relevance_score", 3)
        k = _item_key(copy_item)
        if k and k not in by_key:
            by_key[k] = copy_item

    for item in today_curated:
        k = _item_key(item)
        if k:
            by_key[k] = item

    all_retained = list(by_key.values())
    latest_today = sort_articles([x for x in all_retained if str(x.get("date")) == today_str])
    archive_older = [x for x in all_retained if str(x.get("date")) != today_str]

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    ARCHIVE_PATH.write_text(
        json.dumps(sort_articles(all_retained), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    html_out = render_page(
        latest_articles=latest_today,
        archive_articles=archive_older,
        today_str=today_str,
        generated_at_str=generated_at_str,
    )
    INDEX_PATH.write_text(html_out, encoding="utf-8")


if __name__ == "__main__":
    main()
