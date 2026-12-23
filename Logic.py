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

KEYWORDS_FILE = "KEYWORDS.txt"
PILLARS_FILE = "PILLARS.txt"
PROMPT_FILE = "PROMPT.txt"

DEFAULT_KEYWORDS: list[str] = [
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

DEFAULT_PILLARS: list[str] = [
    "Interoperability",
    "Grid Flexibility",
    "EU Policy",
    "Market & Pilots",
]

DEFAULT_PROMPT_TEMPLATE: str = (
    "You are an editorial analyst for THERCOM-BRIDGE / ODEON (smart energy, "
    "grid flexibility, interoperability standards, and EU energy policy).\n"
    "Select up to 20 of the most relevant articles from the input list and return ONLY a JSON array.\n"
    "Only keep articles with relevance_score >= 3 (drop anything scored 1 or 2).\n"
    "For each selected item, include these exact keys:\n"
    "- pillar: one of {pillars_list}\n"
    "- scope: objective publisher reach, one of 'global', 'eu_regional', 'national', 'local'\n"
    "- relevance_score: integer 3..5 (5 = directly actionable smart-energy/interoperability/EU policy)\n"
    "- title: article title\n"
    "- url: exact url from input\n"
    "- source: exact source from input\n"
    "- published_date: exact YYYY-MM-DD published_date from input\n"
    "- summary: concise 1-2 sentence summary\n"
    "- angle: 1 short sentence on strategic/editorial takeaway\n\n"
    "Input articles:\n{input_articles_json}"
)

GENERIC_PROMPT_WRAPPER: str = (
    "You are an editorial news analyst. Focus on the following brief:\n"
    "{user_brief}\n\n"
    "Select up to 20 of the most relevant articles from the input list and return ONLY a JSON array.\n"
    "Only keep articles with relevance_score >= 3 (drop anything scored 1 or 2).\n"
    "For each selected item, include these exact keys:\n"
    "- pillar: one of {pillars_list}\n"
    "- scope: objective publisher reach, one of 'global', 'eu_regional', 'national', 'local'\n"
    "- relevance_score: integer 3..5 (5 = directly matches the brief)\n"
    "- title: article title\n"
    "- url: exact url from input\n"
    "- source: exact source from input\n"
    "- published_date: exact YYYY-MM-DD published_date from input\n"
    "- summary: concise 1-2 sentence summary\n"
    "- angle: 1 short sentence on strategic/editorial takeaway\n\n"
    "Input articles:\n{input_articles_json}"
)

SCOPES: list[str] = ["global", "eu_regional", "national", "local"]

SCOPE_LABELS: dict[str, str] = {
    "global": "Global",
    "eu_regional": "EU / Regional",
    "national": "National",
    "local": "Local",
}

SCOPE_WEIGHTS: dict[str, int] = {
    "global": 4,
    "eu_regional": 3,
    "national": 2,
    "local": 1,
}

MODELS_TO_TRY: list[str] = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
]

MAX_ARTICLES_PER_KEYWORD = 8
MAX_AGE_DAYS = 14
ARCHIVE_DAYS = 30
MIN_RELEVANCE_SCORE = 3
MAX_RETRY_ROUNDS = 12
MAX_RETRY_SECONDS = 240


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _read_lines_file(path: str, fallback: list[str], label: str) -> list[str]:
    if not os.path.exists(path):
        return list(fallback)
    try:
        with open(path, "r", encoding="utf-8") as f:
            items = [
                line.strip()
                for line in f
                if line.strip() and not line.strip().lstrip().startswith("#")
            ]
        if items:
            _log(f"[{label}] Loaded {len(items)} entries from {path}")
            return items
    except Exception as exc:
        _log(f"[{label}] Failed reading {path} ({exc}), using defaults")
    return list(fallback)


def load_keywords(path: str = KEYWORDS_FILE) -> list[str]:
    return _read_lines_file(path, DEFAULT_KEYWORDS, "KEYWORDS")


def load_pillars(path: str = PILLARS_FILE) -> list[str]:
    return _read_lines_file(path, DEFAULT_PILLARS, "PILLARS")


def load_prompt_template(path: str = PROMPT_FILE) -> str:
    if not os.path.exists(path):
        return DEFAULT_PROMPT_TEMPLATE
    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read().strip()
        if content:
            _log(f"[PROMPT] Loaded template from {path}")
            return content
    except Exception as exc:
        _log(f"[PROMPT] Failed reading {path} ({exc}), using default template")
    return DEFAULT_PROMPT_TEMPLATE


def build_article_schema(pillars: list[str]) -> dict[str, Any]:
    return {
        "type": "ARRAY",
        "items": {
            "type": "OBJECT",
            "properties": {
                "pillar": {"type": "STRING", "enum": pillars},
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


def _render_prompt(
    template: str, pillars: list[str], compact_input: list[dict[str, str]]
) -> str:
    pillars_formatted = ", ".join(f"'{p}'" for p in pillars)
    articles_json = json.dumps(compact_input, ensure_ascii=False)
    rendered = template.replace("{pillars_list}", pillars_formatted)
    if "{input_articles_json}" in rendered:
        return rendered.replace("{input_articles_json}", articles_json)
    return f"{rendered}\n\nInput articles:\n{articles_json}"


KEYWORDS: list[str] = DEFAULT_KEYWORDS
PILLARS: list[str] = DEFAULT_PILLARS
ARTICLE_SCHEMA: dict[str, Any] = build_article_schema(DEFAULT_PILLARS)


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
) -> tuple[list[dict[str, str]], dict[str, str]]:
    """Fetch RSS candidates and return (candidates, url_to_published_date_map)."""
    queries = keywords if keywords else load_keywords(KEYWORDS_FILE)
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)

    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    candidates: list[dict[str, str]] = []
    date_by_norm_url: dict[str, str] = {}

    for kw in queries:
        encoded = urllib.parse.quote_plus(kw)
        feed_url = (
            f"https://news.google.com/rss/search?q={encoded}&hl=en-US&gl=US&ceid=US:en"
        )
        parsed = feedparser.parse(feed_url)
        count_for_kw = 0

        for entry in parsed.entries:
            if count_for_kw >= MAX_ARTICLES_PER_KEYWORD:
                break

            pub_dt = _entry_to_utc_dt(entry)
            if pub_dt and pub_dt < cutoff:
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
            pub_date_str = (
                pub_dt.strftime("%Y-%m-%d")
                if pub_dt
                else datetime.now(timezone.utc).strftime("%Y-%m-%d")
            )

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

    _log(f"[RSS] Total unique candidates fetched: {len(candidates)}")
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
            SCOPE_WEIGHTS.get(_coerce_scope(a.get("scope")), 2),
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
    pillars: list[str] | None = None,
    prompt_template: str | None = None,
) -> list[dict[str, Any]]:
    if not candidates:
        return []

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY / GOOGLE_API_KEY")

    active_pillars = [p.strip() for p in (pillars or []) if p and p.strip()]
    if not active_pillars:
        active_pillars = load_pillars(PILLARS_FILE)
    schema = build_article_schema(active_pillars)

    custom_prompt = (prompt_template or "").strip()
    if custom_prompt:
        if "{pillars_list}" in custom_prompt or "{input_articles_json}" in custom_prompt:
            active_template = custom_prompt
        else:
            active_template = GENERIC_PROMPT_WRAPPER.replace("{user_brief}", custom_prompt)
    else:
        active_template = load_prompt_template(PROMPT_FILE)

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
    prompt = _render_prompt(active_template, active_pillars, compact_input)

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=45_000),
    )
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
                            "thinking_config": types.ThinkingConfig(thinking_level="low"),
                        }
                        if use_schema:
                            cfg_kwargs["response_schema"] = schema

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
                            score = _coerce_score(row.get("relevance_score"))
                            if score < MIN_RELEVANCE_SCORE:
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
                            if pillar not in active_pillars:
                                pillar = active_pillars[0]

                            pub_date = (
                                date_by_norm_url.get(norm_u)
                                or str(row.get("published_date") or "").strip()
                                or edition_date
                            )

                            curated.append(
                                {
                                    "pillar": pillar,
                                    "scope": _coerce_scope(row.get("scope")),
                                    "relevance_score": score,
                                    "title": title,
                                    "url": url,
                                    "norm_url": norm_u,
                                    "source": str(
                                        row.get("source") or "News Feed"
                                    ).strip(),
                                    "date": edition_date,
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
                        if "503" in str(exc) or "UNAVAILABLE" in str(exc):
                            break

            wait_s = min(30.0, (2 ** min(round_num, 4)) + random.uniform(0.5, 2.0))
            _log(f"[CURATE] Round {round_num} failed, retrying in {wait_s:.1f}s...")
            time.sleep(wait_s)
    finally:
        client.close()

    raise RuntimeError(
        f"Gemini curation failed after {MAX_RETRY_ROUNDS} rounds"
    ) from last_error
