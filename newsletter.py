from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

from supabase import create_client

from Logic import (
    ARCHIVE_DAYS,
    KEYWORDS as DEFAULT_KEYWORDS,
    _log,
    curate_articles,
    fetch_news,
)


def _resolve_max_age_days() -> int:
    event_name = (os.environ.get("GITHUB_EVENT_NAME") or "").strip().lower()
    raw_days = (os.environ.get("MAX_AGE_DAYS") or "").strip()

    if raw_days:
        try:
            return max(1, min(30, int(raw_days)))
        except ValueError:
            _log(f"[CONFIG] Invalid MAX_AGE_DAYS={raw_days!r}, using event default")

    if event_name == "schedule":
        return 1
    return 7


def main() -> None:
    supabase_url = os.environ["SUPABASE_URL"]
    supabase_key = os.environ["SUPABASE_SERVICE_KEY"]
    target_user_id = (os.environ.get("TARGET_USER_ID") or "").strip()
    max_age_days = _resolve_max_age_days()
    sb = create_client(supabase_url, supabase_key)

    now_utc = datetime.now(timezone.utc)
    today_str = now_utc.strftime("%Y-%m-%d")
    cutoff_str = (now_utc - timedelta(days=ARCHIVE_DAYS)).strftime("%Y-%m-%d")

    query = sb.table("user_configs").select("*")
    if target_user_id:
        query = query.eq("user_id", target_user_id)

    configs_resp = query.execute()
    configs: list[dict[str, Any]] = configs_resp.data or []
    _log(
        f"[SUPABASE] Found {len(configs)} user config(s) to process "
        f"(max_age_days={max_age_days})"
    )

    for cfg in configs:
        user_id = cfg["user_id"]
        keywords = [k.strip() for k in (cfg.get("keywords") or []) if k and k.strip()]
        if not keywords:
            keywords = DEFAULT_KEYWORDS

        pillars = [p.strip() for p in (cfg.get("pillars") or []) if p and p.strip()]
        prompt_template = (cfg.get("prompt_template") or "").strip()

        _log(f"[USER {user_id}] Fetching news for {len(keywords)} keywords...")
        candidates, date_by_norm_url = fetch_news(
            keywords=keywords, max_age_days=max_age_days
        )
        if not candidates:
            _log(f"[USER {user_id}] No candidates found for {today_str}")
            continue

        curated = curate_articles(
            candidates,
            date_by_norm_url,
            edition_date=today_str,
            pillars=pillars or None,
            prompt_template=prompt_template or None,
        )
        if not curated:
            continue

        rows = [
            {
                "user_id": user_id,
                "norm_url": a["norm_url"] or a["url"],
                "url": a["url"],
                "title": a["title"],
                "source": a.get("source") or "News Feed",
                "pillar": a["pillar"],
                "scope": a.get("scope") or "national",
                "relevance_score": int(a.get("relevance_score") or 3),
                "published_date": a.get("published_date") or today_str,
                "summary": a.get("summary") or "",
                "angle": a.get("angle") or "",
            }
            for a in curated
        ]

        sb.table("articles").upsert(rows, on_conflict="user_id,norm_url").execute()
        _log(f"[USER {user_id}] Upserted {len(rows)} articles")

        # Keep favourited articles forever; prune old unfavourited ones
        fav_resp = (
            sb.table("favourites")
            .select("article_id")
            .eq("user_id", user_id)
            .execute()
        )
        fav_ids = {r["article_id"] for r in (fav_resp.data or [])}

        old_resp = (
            sb.table("articles")
            .select("id")
            .eq("user_id", user_id)
            .lt("published_date", cutoff_str)
            .execute()
        )
        to_delete = [
            r["id"] for r in (old_resp.data or []) if r["id"] not in fav_ids
        ]
        if to_delete:
            sb.table("articles").delete().in_("id", to_delete).execute()
            _log(f"[USER {user_id}] Pruned {len(to_delete)} expired articles")


if __name__ == "__main__":
    main()
