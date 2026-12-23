from __future__ import annotations

import json
import os
import random
import re
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any

import feedparser
from google import genai
from google.genai import types

KEYWORDS: list[str] = [
    "SAREF OR SAREF4ENER",
    '"smart home" interoperability energy',
    '"heat pump" UK OR Europe',
    '"smart meter" UK OR Europe',
    '"dynamic tariff" OR "time-of-use" energy',
    "vehicle-to-grid OR V2G Europe OR UK",
    '"demand response" OR "grid flexibility" Europe OR UK',
    '"smart home" privacy OR cybersecurity GDPR',
    '"federated learning" energy OR grid',
    '"Horizon Europe" energy OR "smart buildings"',
    '"open source" "smart energy" OR "home assistant"',
    "site:euractiv.com energy OR grid OR heat pump",
    "site:smart-energy.com flexibility OR grid OR meter",
    "site:current-news.co.uk flexibility OR grid OR heat pump",
]

PILLARS: list[str] = [
    "Interoperability",
    "Grid Flexibility",
    "EU Policy",
    "Market & Pilots",
]

SCOPES: list[str] = ["global", "eu_regional", "national", "local"]

SCOPE_LABELS: dict[str, str] = {
    "global": "Global",
    "eu_regional": "EU / Regional",
    "national": "National",
    "local": "Local",
}

MODELS_TO_TRY: list[str] = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.1-flash-lite",
    "gemini-4-hydrogen",
]

MAX_ARTICLES_PER_KEYWORD = 8
MAX_AGE_DAYS = 1
ARCHIVE_DAYS = 30
MAX_RETRY_ROUNDS = 12
MAX_RETRY_SECONDS = 240

ARTICLE_SCHEMA: dict[str, Any] = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "pillar": {"type": "STRING", "enum": PILLARS},
            "scope": {"type": "STRING", "enum": SCOPES},
            "relevance_score": {"type": "INTEGER"},
            "title": {"type": "STRING"},
            "url": {"type": "STRING"},
            "source": {"type": "STRING"},
            "published_date": {"type": "STRING"},
            "summary": {"type": "STRING"},
            "angle": {"type": "STRING"},
        },
        "required": [
            "pillar",
            "scope",
            "relevance_score",
            "title",
            "url",
            "source",
            "published_date",
            "summary",
            "angle",
        ],
    },
}


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def normalize_title(title: str) -> str:
    cleaned = re.sub(r"\s+-\s+[^-]+$", "", (title or "").strip())
    cleaned = re.sub(r"[^a-z0-9]+", " ", cleaned.lower()).strip()
    return cleaned


def normalize_url(url: str) -> str:
    if not url:
        return ""
    parsed = urllib.parse.urlparse(url.strip())
    qs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    filtered_qs = [
        (k, v)
        for k, v in qs
        if not k.lower().startswith(("utm_", "fbclid", "gclid", "oc"))
    ]
    clean_query = urllib.parse.urlencode(filtered_qs)
    clean_path = parsed.path.rstrip("/")
    return urllib.parse.urlunparse(
        (parsed.scheme.lower(), parsed.netloc.lower(), clean_path, "", clean_query, "")
    )


def _split_google_news_title(raw_title: str) -> tuple[str, str]:
    parts = raw_title.rsplit(" - ", 1)
    if len(parts) == 2 and len(parts[1].strip()) <= 60:
        return parts[0].strip(), parts[1].strip()
    return raw_title.strip(), "News Feed"


def _entry_to_utc_dt(entry: Any) -> datetime | None:
    parsed_time = getattr(entry, "published_parsed", None) or getattr(
        entry, "updated_parsed", None
    )
    if not parsed_time:
        return None
    try:
        ts = time.mktime(parsed_time)
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    except (OverflowError, ValueError, TypeError):
        return None


def fetch_news(
    keywords: list[str] | None = None,
    max_age_days: int = MAX_AGE_DAYS,
    only_today: bool = True,
) -> tuple[list[dict[str, str]], dict[str, str]]:
    """Fetch RSS candidates for the current day only and return (candidates, url_to_published_date_map)."""
    queries = keywords if keywords else KEYWORDS
    now_utc = datetime.now(timezone.utc)
    today_str = now_utc.strftime("%Y-%m-%d")
    cutoff = now_utc - timedelta(days=max_age_days)

    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    candidates: list[dict[str, str]] = []
    date_by_norm_url: dict[str, str] = {}

    for kw in queries:
        query_with_window = f"{kw} when:1d" if only_today else kw
        encoded = urllib.parse.quote_plus(query_with_window)
        feed_url = (
            f"https://news.google.com/rss/search?q={encoded}&hl=en-US&gl=US&ceid=US:en"
        )
        parsed = feedparser.parse(feed_url)
        count_for_kw = 0

        for entry in parsed.entries:
            if count_for_kw >= MAX_ARTICLES_PER_KEYWORD:
                break

            pub_dt = _entry_to_utc_dt(entry)
            if not pub_dt:
                continue
            if only_today and pub_dt.strftime("%Y-%m-%d") != today_str:
                continue
            if not only_today and pub_dt < cutoff:
                continue

            raw_title = (getattr(entry, "title", "") or "").strip()
            raw_link = (getattr(entry, "link", "") or "").strip()
            if not raw_title or not raw_link:
                continue

            norm_url = normalize_url(raw_link)
            norm_title = normalize_title(raw_title)
            if not norm_url or not norm_title:
                continue
            if norm_url in seen_urls or norm_title in seen_titles:
                continue

            title, source = _split_google_news_title(raw_title)
            pub_date_str = pub_dt.strftime("%Y-%m-%d")

            seen_urls.add(norm_url)
            seen_titles.add(norm_title)
            date_by_norm_url[norm_url] = pub_date_str
            count_for_kw += 1

            candidates.append(
                {
                    "keyword": kw,
                    "title": title,
                    "source": source,
                    "url": raw_link,
                    "norm_url": norm_url,
                    "published_date": pub_date_str,
                }
            )

    _log(f"[RSS] Total unique candidates fetched for {today_str}: {len(candidates)}")
    return candidates, date_by_norm_url


def _coerce_scope(val: Any) -> str:
    s = str(val or "").strip().lower()
    if s in SCOPES:
        return s
    if "eu" in s or "regional" in s or "europe" in s:
        return "eu_regional"
    if "global" in s or "international" in s:
        return "global"
    if "local" in s or "city" in s or "municipal" in s:
        return "local"
    return "national"


def _coerce_score(val: Any) -> int:
    try:
        n = int(val)
        return max(1, min(5, n))
    except (TypeError, ValueError):
        return 3


def sort_articles(articles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        articles,
        key=lambda a: (
            _coerce_score(a.get("relevance_score", 3)),
            str(a.get("published_date", "")),
        ),
        reverse=True,
    )


def _extract_json_array(raw_text: str) -> list[Any]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    parsed = json.loads(cleaned)
    return parsed if isinstance(parsed, list) else []


def curate_articles(
    candidates: list[dict[str, str]],
    date_by_norm_url: dict[str, str],
    edition_date: str,
) -> list[dict[str, Any]]:
    if not candidates:
        return []

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY / GOOGLE_API_KEY")

    compact_input = [
        {
            "title": c["title"],
            "source": c["source"],
            "url": c["url"],
            "published_date": c["published_date"],
            "keyword": c["keyword"],
        }
        for c in candidates[:60]
    ]

    prompt = (
        "You are an editorial analyst for THERCOM-BRIDGE / ODEON (smart energy, "
        "grid flexibility, interoperability standards, and EU energy policy).\n"
        "Select up to 20 of the most relevant articles from the input list and return ONLY a JSON array.\n"
        "For each selected item, include these exact keys:\n"
        "- pillar: one of 'Interoperability', 'Grid Flexibility', 'EU Policy', 'Market & Pilots'\n"
        "- scope: objective publisher reach, one of 'global', 'eu_regional', 'national', 'local'\n"
        "- relevance_score: integer 1..5 (5 = directly actionable smart-energy/interoperability/EU policy)\n"
        "- title: article title\n"
        "- url: exact url from input\n"
        "- source: exact source from input\n"
        "- published_date: exact YYYY-MM-DD published_date from input\n"
        "- summary: concise 1-2 sentence summary\n"
        "- angle: 1 short sentence on strategic/editorial takeaway\n\n"
        f"Input articles:\n{json.dumps(compact_input, ensure_ascii=False)}"
    )

    client = genai.Client(api_key=api_key)
    deadline = time.monotonic() + MAX_RETRY_SECONDS
    last_error: Exception | None = None

    try:
        for round_num in range(1, MAX_RETRY_ROUNDS + 1):
            for model_name in MODELS_TO_TRY:
                for use_schema in (True, False):
                    if time.monotonic() > deadline:
                        raise RuntimeError(
                            f"Gemini curation timed out after {MAX_RETRY_SECONDS}s"
                        ) from last_error

                    try:
                        cfg_kwargs: dict[str, Any] = {
                            "response_mime_type": "application/json",
                            "temperature": 0.2,
                        }
                        if use_schema:
                            cfg_kwargs["response_schema"] = ARTICLE_SCHEMA

                        response = client.models.generate_content(
                            model=model_name,
                            contents=prompt,
                            config=types.GenerateContentConfig(**cfg_kwargs),
                        )
                        parsed = _extract_json_array(response.text or "")
                        if not parsed:
                            _log(
                                f"[CURATE] round {round_num} {model_name} (schema={use_schema}) returned empty list"
                            )
                            continue

                        curated: list[dict[str, Any]] = []
                        seen_ids: set[str] = set()
                        for row in parsed:
                            if not isinstance(row, dict):
                                continue
                            url = str(row.get("url") or "").strip()
                            title = str(row.get("title") or "").strip()
                            if not url or not title:
                                continue
                            norm_u = normalize_url(url)
                            norm_t = normalize_title(title)
                            dedup_key = norm_u or norm_t
                            if not dedup_key or dedup_key in seen_ids:
                                continue
                            seen_ids.add(dedup_key)

                            pillar = row.get("pillar")
                            if pillar not in PILLARS:
                                pillar = PILLARS[0]

                            pub_date = (
                                date_by_norm_url.get(norm_u)
                                or str(row.get("published_date") or "").strip()
                                or edition_date
                            )

                            curated.append(
                                {
                                    "pillar": pillar,
                                    "scope": _coerce_scope(row.get("scope")),
                                    "relevance_score": _coerce_score(
                                        row.get("relevance_score")
                                    ),
                                    "title": title,
                                    "url": url,
                                    "norm_url": norm_u,
                                    "source": str(
                                        row.get("source") or "News Feed"
                                    ).strip(),
                                    "date": pub_date,
                                    "published_date": pub_date,
                                    "summary": str(row.get("summary") or "").strip(),
                                    "angle": str(row.get("angle") or "").strip(),
                                }
                            )

                        if curated:
                            _log(
                                f"[CURATE] Success on round {round_num} with {model_name} (schema={use_schema}): {len(curated)} items"
                            )
                            return sort_articles(curated)
                    except Exception as exc:
                        last_error = exc
                        _log(
                            f"[CURATE] round {round_num} {model_name} (schema={use_schema}) error: {exc}"
                        )

            wait_s = min(30.0, (2 ** min(round_num, 4)) + random.uniform(0.5, 2.0))
            _log(f"[CURATE] Round {round_num} failed, retrying in {wait_s:.1f}s...")
            time.sleep(wait_s)
    finally:
        client.close()

    raise RuntimeError(
        f"Gemini curation failed after {MAX_RETRY_ROUNDS} rounds"
    ) from last_error


def reorganize_archive_by_day(
    archive_path: str = "data/archive.json",
    new_articles: list[dict[str, Any]] | None = None,
    keep_days: int = ARCHIVE_DAYS,
) -> dict[str, list[dict[str, Any]]]:
    """
    Retroactively reorganize archive.json so every article is grouped under its
    actual published_date (YYYY-MM-DD), deduplicated, and sorted newest-day-first.
    """
    all_articles: list[dict[str, Any]] = []

    if os.path.exists(archive_path):
        try:
            with open(archive_path, "r", encoding="utf-8") as f:
                raw = json.load(f)

            if isinstance(raw, list):
                all_articles.extend(x for x in raw if isinstance(x, dict))
            elif isinstance(raw, dict):
                if isinstance(raw.get("editions"), list):
                    for ed in raw["editions"]:
                        if isinstance(ed, dict) and isinstance(ed.get("articles"), list):
                            all_articles.extend(
                                x for x in ed["articles"] if isinstance(x, dict)
                            )
                else:
                    for val in raw.values():
                        if isinstance(val, list):
                            all_articles.extend(x for x in val if isinstance(x, dict))
        except Exception as exc:
            _log(f"[ARCHIVE] Could not read {archive_path} ({exc}), starting fresh")

    if new_articles:
        all_articles.extend(new_articles)

    cutoff_str = (datetime.now(timezone.utc) - timedelta(days=keep_days)).strftime(
        "%Y-%m-%d"
    )

    by_day: dict[str, list[dict[str, Any]]] = {}
    seen_global: set[str] = set()

    for art in all_articles:
        day = str(art.get("published_date") or art.get("date") or "").strip()[:10]
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
            continue
        if day < cutoff_str:
            continue

        norm_u = art.get("norm_url") or normalize_url(str(art.get("url") or ""))
        norm_t = normalize_title(str(art.get("title") or ""))
        dedup_key = norm_u or norm_t
        if not dedup_key or dedup_key in seen_global:
            continue
        seen_global.add(dedup_key)

        art_copy = dict(art)
        art_copy["date"] = day
        art_copy["published_date"] = day
        art_copy["norm_url"] = norm_u
        by_day.setdefault(day, []).append(art_copy)

    # Sort editions newest day first, and articles inside each day by score/date
    sorted_archive: dict[str, list[dict[str, Any]]] = {
        day: sort_articles(items)
        for day, items in sorted(by_day.items(), key=lambda kv: kv[0], reverse=True)
    }

    os.makedirs(os.path.dirname(archive_path) or ".", exist_ok=True)
    with open(archive_path, "w", encoding="utf-8") as f:
        json.dump(sorted_archive, f, ensure_ascii=False, indent=2)

    _log(
        f"[ARCHIVE] Reorganized {len(seen_global)} articles across {len(sorted_archive)} days in {archive_path}"
    )
    return sorted_archive
