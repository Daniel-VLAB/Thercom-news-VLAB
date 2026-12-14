import calendar
import html
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

import feedparser
from google import genai
from google.genai import types
from google.genai.errors import ServerError

# Mapped to the 4 ODEON / THERCOM-BRIDGE Content Pillars (UK/EU focus)
KEYWORDS = [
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

MAX_ARTICLES_PER_KEYWORD = 6
MAX_AGE_DAYS = 7
ARCHIVE_PATH = Path("data/archive.json")
ARCHIVE_DAYS = 30

MODELS_TO_TRY = [
    "gemini-3.8-flash",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
]

PILLARS = {
    "interop": ("Interoperability & Standards", "Interoperability"),
    "privacy": ("Privacy & Security", "Privacy"),
    "comfort": ("Comfort & Empowerment", "Empowerment"),
    "innovation": ("Innovation, Open Source & EU Policy", "Innovation & EU"),
}

ARTICLE_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "pillar": {
                "type": "STRING",
                "enum": ["interop", "privacy", "comfort", "innovation"],
            },
            "title": {"type": "STRING"},
            "url": {"type": "STRING"},
            "summary": {"type": "STRING"},
            "angle": {"type": "STRING"},
        },
        "required": ["pillar", "title", "url", "summary", "angle"],
    },
}


def _normalize_title(title: str) -> str:
    cleaned = re.sub(r"\s+[-–—|]\s+[^-–—|]+$", "", title.strip())
    return re.sub(r"\s+", " ", cleaned).strip().lower()


def _normalize_url(url: str) -> str:
    parts = urlsplit(url.strip())
    clean_path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), clean_path, "", ""))


def load_archive() -> list[dict]:
    if not ARCHIVE_PATH.exists():
        return []
    try:
        items = json.loads(ARCHIVE_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []

    cutoff = (datetime.now(timezone.utc) - timedelta(days=ARCHIVE_DAYS)).strftime("%Y-%m-%d")
    return [item for item in items if item.get("date", "") >= cutoff]


def save_archive(items: list[dict]) -> None:
    ARCHIVE_PATH.parent.mkdir(parents=True, exist_ok=True)
    ARCHIVE_PATH.write_text(
        json.dumps(items, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def fetch_news(
    keywords: list[str],
    archived_titles: set[str],
    archived_urls: set[str] | None = None,
) -> str:
    sections = []
    seen_titles = {_normalize_title(t) for t in archived_titles}
    seen_urls = {_normalize_url(u) for u in (archived_urls or set()) if u}
    cutoff_dt = datetime.now(timezone.utc) - timedelta(days=MAX_AGE_DAYS)
    total_fetched = 0

    for kw in keywords:
        query = f"{kw} when:{MAX_AGE_DAYS}d"
        url = (
            f"https://news.google.com/rss/search?"
            f"q={quote(query)}&hl=en-GB&gl=GB&ceid=GB:en"
        )
        feed = feedparser.parse(url)

        fresh_entries = []
        for entry in feed.entries:
            parsed_time = entry.get("published_parsed")
            if not parsed_time:
                continue
            pub_dt = datetime.fromtimestamp(calendar.timegm(parsed_time), tz=timezone.utc)
            if pub_dt >= cutoff_dt:
                fresh_entries.append((pub_dt, entry))

        # Sort newest first before applying the per-keyword cap
        fresh_entries.sort(key=lambda pair: pair[0], reverse=True)

        items = []
        for pub_dt, entry in fresh_entries:
            if len(items) >= MAX_ARTICLES_PER_KEYWORD:
                break
            norm_title = _normalize_title(entry.title)
            norm_url = _normalize_url(entry.link)
            if norm_title not in seen_titles and (not norm_url or norm_url not in seen_urls):
                seen_titles.add(norm_title)
                if norm_url:
                    seen_urls.add(norm_url)
                pub_str = pub_dt.strftime("%Y-%m-%d")
                items.append(f"- [{pub_str}] {entry.title} | {entry.link}")
                total_fetched += 1

        if items:
            sections.append(f"### Query: {kw}\n" + "\n".join(items))

    print(f"RSS fetched {total_fetched} fresh headlines (<= {MAX_AGE_DAYS}d) across {len(sections)} queries.")
    return "\n\n".join(sections)


def _is_retryable_error(exc: Exception) -> bool:
    if isinstance(exc, ServerError):
        return True
    msg = str(exc)
    return any(code in msg for code in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED"))


def _infer_pillar_from_query(query: str) -> str:
    q = query.lower()
    if any(k in q for k in ("saref", "interoperability", "heat pump", "smart meter")):
        return "interop"
    if any(k in q for k in ("privacy", "cybersecurity", "gdpr")):
        return "privacy"
    if any(k in q for k in ("dynamic tariff", "time-of-use", "v2g", "vehicle-to-grid", "demand response", "flexibility")):
        return "comfort"
    return "innovation"


def _fallback_from_raw_news(raw_news: str, limit: int = 10) -> list[dict]:
    fallback_items: list[dict] = []
    seen_titles: set[str] = set()
    seen_urls: set[str] = set()
    current_pillar = "innovation"
    line_pattern = re.compile(r"^-\s*\[\d{4}-\d{2}-\d{2}\]\s*(.+?)\s*\|\s*(https?://\S+)\s*$")

    for line in raw_news.splitlines():
        line = line.strip()
        if line.startswith("### Query:"):
            current_pillar = _infer_pillar_from_query(line)
            continue
        match = line_pattern.match(line)
        if not match:
            continue
        title, url = match.group(1).strip(), match.group(2).strip()
        nt = _normalize_title(title)
        nu = _normalize_url(url)
        if nt in seen_titles or (nu and nu in seen_urls):
            continue
        seen_titles.add(nt)
        if nu:
            seen_urls.add(nu)
        fallback_items.append({
            "pillar": current_pillar,
            "title": title,
            "url": url,
            "summary": "Automatically surfaced from RSS feed during temporary AI curation outage.",
            "angle": f"Relevant smart-energy market signal for THERCOM-BRIDGE & ODEON: {title}",
        })
        if len(fallback_items) >= limit:
            break

    print(f"Fallback parser prepared {len(fallback_items)} raw articles without AI curation.")
    return fallback_items


def curate_articles(raw_news: str) -> list[dict]:
    client = genai.Client()  # Reads GEMINI_API_KEY from environment
    prompt = f"""You are the communications editor for V-LAB's THERCOM-BRIDGE / ODEON smart-energy project.
Using ONLY the headlines and links below, select the most relevant stories.

Pillar definitions:
- "interop": Interoperability & Standards (SAREF, smart home/heat pump standards, protocols)
- "privacy": Privacy & Security (GDPR, data sovereignty, edge privacy, IoT cybersecurity)
- "comfort": Comfort & Empowerment (consumer flexibility, dynamic tariffs, V2G, thermal comfort)
- "innovation": Innovation, Open Source & EU Policy (Horizon Europe, EPBD, federated learning, open source)

Rules:
- Select 8 to 12 of the most relevant stories total, balanced across the 4 pillars whenever possible.
- Prioritize UK and European Union news, regulations, and energy pilots; skip US-only consumer product news unless it introduces a major technical standard.
- Write a 1-2 sentence "summary" of why each story matters, and a sharp 1-sentence "angle" for LinkedIn connecting it to THERCOM-BRIDGE.
- Preserve the exact "title" and "url" strings from the input.

Articles:
{raw_news}
"""
    response = None
    max_attempts_per_model = 3

    for model_name in MODELS_TO_TRY:
        for attempt in range(1, max_attempts_per_model + 1):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=ARTICLE_SCHEMA,
                    ),
                )
                break
            except Exception as exc:
                if not _is_retryable_error(exc):
                    print(f"Model {model_name} failed with non-retryable error: {exc}")
                    break
                if attempt < max_attempts_per_model:
                    sleep_seconds = 2 ** attempt
                    print(
                        f"Gemini {model_name} temporary error (attempt {attempt}/{max_attempts_per_model}); "
                        f"retrying in {sleep_seconds}s..."
                    )
                    time.sleep(sleep_seconds)
                else:
                    print(f"Gemini {model_name} unavailable after {max_attempts_per_model} attempts.")
        if response is not None:
            break

    if response is None:
        return _fallback_from_raw_news(raw_news)

    text = (response.text or "").strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as e:
        print(f"JSON decode failed: {e}\nRaw output: {text[:500]}")
        return _fallback_from_raw_news(raw_news)

    if isinstance(parsed, dict):
        for val in parsed.values():
            if isinstance(val, list):
                parsed = val
                break

    if not isinstance(parsed, list):
        print(f"Unexpected JSON type: {type(parsed)}")
        return _fallback_from_raw_news(raw_news)

    valid = []
    seen_curated_titles: set[str] = set()
    seen_curated_urls: set[str] = set()
    for item in parsed:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title", "")).strip()
        url = str(item.get("url", "")).strip()
        if not title or not url:
            continue
        nt = _normalize_title(title)
        nu = _normalize_url(url)
        if nt in seen_curated_titles or (nu and nu in seen_curated_urls):
            continue
        seen_curated_titles.add(nt)
        if nu:
            seen_curated_urls.add(nu)
        pillar = item.get("pillar", "innovation")
        if pillar not in PILLARS:
            pillar = "innovation"
        valid.append({
            "pillar": pillar,
            "title": title,
            "url": url,
            "summary": str(item.get("summary", "")).strip(),
            "angle": str(item.get("angle", "")).strip(),
        })
    print(f"Gemini curated {len(valid)} articles.")
    return valid if valid else _fallback_from_raw_news(raw_news)


def render_card(item: dict, show_date: bool = False) -> str:
    pillar_key = item["pillar"]
    _, short_label = PILLARS[pillar_key]
    safe_url = html.escape(item["url"], quote=True)
    safe_title = html.escape(item["title"])
    safe_summary = html.escape(item["summary"])
    safe_angle = html.escape(item["angle"])
    date_tag = f'<span class="date-tag">{html.escape(item["date"])}</span>' if show_date else ""

    return f"""    <article class="card" data-pillar="{pillar_key}">
      <div class="card-top">
        <div class="card-badges">
          <span class="badge badge-{pillar_key}">{short_label}</span>
          {date_tag}
        </div>
        <a class="read-link" href="{safe_url}" target="_blank" rel="noopener">Read article &#8599;</a>
      </div>
      <h3><a href="{safe_url}" target="_blank" rel="noopener">{safe_title}</a></h3>
      <p class="summary">{safe_summary}</p>
      <div class="angle-box">
        <div class="angle-header">
          <span class="angle-label">LinkedIn / Newsjacking Angle</span>
          <button class="copy-btn" type="button" onclick="copyAngle(this)">Copy</button>
        </div>
        <p class="angle-text">{safe_angle}</p>
      </div>
    </article>"""


def render_latest_html(items: list[dict]) -> str:
    if not items:
        return '<div class="empty-state">No matching articles found yet.</div>'

    sections = []
    for key, (pillar_title, _) in PILLARS.items():
        group = [i for i in items if i["pillar"] == key]
        if not group:
            continue
        cards = "\n".join(render_card(i) for i in group)
        sections.append(f"""<section class="pillar" data-pillar="{key}">
  <div class="pillar-header">
    <h2>{html.escape(pillar_title)}</h2>
  </div>
  <div class="grid">
{cards}
  </div>
</section>""")
    return "\n".join(sections)


def render_archive_html(items: list[dict]) -> str:
    if not items:
        return '<div class="empty-state">No previous editions archived yet. Tomorrow&#39;s run will move today&#39;s stories here automatically.</div>'

    by_date: dict[str, list[dict]] = {}
    for item in items:
        by_date.setdefault(item["date"], []).append(item)

    sections = []
    for date_str in sorted(by_date.keys(), reverse=True):
        try:
            label = datetime.strptime(date_str, "%Y-%m-%d").strftime("%d %b %Y")
        except ValueError:
            label = date_str
        cards = "\n".join(render_card(i, show_date=False) for i in by_date[date_str])
        sections.append(f"""<section class="archive-day">
  <div class="pillar-header">
    <h2>{html.escape(label)}</h2>
  </div>
  <div class="grid">
{cards}
  </div>
</section>""")
    return "\n".join(sections)


def render_page(latest_items: list[dict], past_items: list[dict]) -> str:
    updated = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    latest_html = render_latest_html(latest_items)
    archive_html = render_archive_html(past_items)

    template = r"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>THERCOM-BRIDGE / ODEON — News Radar</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <style>
    :root {
      --bg: #0b1120;
      --bg-glow: radial-gradient(circle at 15% 0%, rgba(14, 165, 233, 0.14), transparent 45%),
                 radial-gradient(circle at 85% 0%, rgba(132, 204, 22, 0.10), transparent 40%);
      --surface: #131c31;
      --surface-hover: #18233d;
      --border: #24324d;
      --border-hover: #38bdf8;
      --text: #f1f5f9;
      --text-secondary: #cbd5e1;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --green: #84cc16;
      --angle-bg: rgba(132, 204, 22, 0.08);
      --angle-border: rgba(132, 204, 22, 0.35);
      --angle-text: #d9f99d;
      --pill-bg: #1e293b;
      --pill-active-bg: #38bdf8;
      --pill-active-text: #0b1120;
      --shadow: 0 10px 25px -12px rgba(0, 0, 0, 0.55);
    }

    [data-theme="light"] {
      --bg: #f8fafc;
      --bg-glow: radial-gradient(circle at 15% 0%, rgba(0, 51, 141, 0.07), transparent 45%),
                 radial-gradient(circle at 85% 0%, rgba(132, 204, 22, 0.09), transparent 40%);
      --surface: #ffffff;
      --surface-hover: #ffffff;
      --border: #e2e8f0;
      --border-hover: #0284c7;
      --text: #0f172a;
      --text-secondary: #334155;
      --muted: #64748b;
      --accent: #0369a1;
      --green: #65a30d;
      --angle-bg: #f7fee7;
      --angle-border: #bef264;
      --angle-text: #365314;
      --pill-bg: #e2e8f0;
      --pill-active-bg: #0f172a;
      --pill-active-text: #ffffff;
      --shadow: 0 8px 20px -10px rgba(15, 23, 42, 0.12);
    }

    * { box-sizing: border-box; }

    body {
      font-family: "Inter", system-ui, -apple-system, sans-serif;
      background-color: var(--bg);
      background-image: var(--bg-glow);
      background-attachment: fixed;
      color: var(--text);
      margin: 0;
      padding: 2.25rem 1.25rem 3.5rem;
      line-height: 1.6;
      transition: background-color 0.2s ease, color 0.2s ease;
    }

    main { max-width: 1100px; margin: 0 auto; }

    header {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: flex-start;
      gap: 1rem;
      padding-bottom: 1.5rem;
      margin-bottom: 1.25rem;
      border-bottom: 1px solid var(--border);
    }

    .eyebrow {
      display: inline-flex;
      align-items: center;
      gap: 0.45rem;
      font-size: 0.75rem;
      font-weight: 600;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: var(--green);
      margin-bottom: 0.4rem;
    }

    .dot {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: var(--green);
      box-shadow: 0 0 8px var(--green);
    }

    h1 {
      margin: 0;
      font-size: clamp(1.6rem, 3vw, 2.2rem);
      font-weight: 700;
      letter-spacing: -0.025em;
      line-height: 1.2;
    }

    .meta { margin-top: 0.45rem; color: var(--muted); font-size: 0.875rem; }

    .header-actions { display: flex; align-items: center; gap: 0.6rem; }

    .theme-btn {
      background: var(--surface);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 0.45rem 0.9rem;
      font-size: 0.82rem;
      font-weight: 500;
      cursor: pointer;
      transition: border-color 0.2s ease, transform 0.15s ease;
    }

    .theme-btn:hover { border-color: var(--border-hover); transform: translateY(-1px); }

    .controls {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 1rem;
      margin-bottom: 2rem;
    }

    .view-tabs {
      display: inline-flex;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 0.25rem;
      gap: 0.25rem;
    }

    .view-tab {
      background: transparent;
      color: var(--muted);
      border: none;
      border-radius: 7px;
      padding: 0.42rem 0.9rem;
      font-size: 0.84rem;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.15s ease;
    }

    .view-tab.active {
      background: var(--pill-active-bg);
      color: var(--pill-active-text);
    }

    .filters { display: flex; flex-wrap: wrap; gap: 0.5rem; }

    .filter-pill {
      background: var(--pill-bg);
      color: var(--text-secondary);
      border: 1px solid transparent;
      border-radius: 999px;
      padding: 0.4rem 0.9rem;
      font-size: 0.82rem;
      font-weight: 500;
      cursor: pointer;
      transition: all 0.15s ease;
    }

    .filter-pill:hover { border-color: var(--border-hover); }

    .filter-pill.active {
      background: var(--pill-active-bg);
      color: var(--pill-active-text);
      font-weight: 600;
    }

    .view-panel.hidden, .pillar.hidden, .archive-day.hidden, .card.hidden { display: none; }

    .pillar, .archive-day { margin-bottom: 2.5rem; }

    .pillar-header { display: flex; align-items: center; margin-bottom: 1rem; }

    .pillar-header h2 {
      margin: 0;
      font-size: 1.2rem;
      font-weight: 700;
      color: var(--text);
      border-left: 4px solid var(--green);
      padding-left: 0.75rem;
      letter-spacing: -0.01em;
    }

    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(340px, 1fr));
      gap: 1.15rem;
    }

    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 1.25rem;
      display: flex;
      flex-direction: column;
      gap: 0.75rem;
      box-shadow: var(--shadow);
      transition: transform 0.18s ease, border-color 0.18s ease, background-color 0.18s ease;
    }

    .card:hover {
      transform: translateY(-3px);
      border-color: var(--border-hover);
      background: var(--surface-hover);
    }

    .card-top {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 0.5rem;
    }

    .card-badges { display: flex; align-items: center; gap: 0.45rem; }

    .badge {
      font-size: 0.72rem;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      padding: 0.22rem 0.6rem;
      border-radius: 999px;
      background: rgba(56, 189, 248, 0.14);
      color: var(--accent);
    }

    .badge-privacy { background: rgba(168, 85, 247, 0.16); color: #c084fc; }
    .badge-comfort { background: rgba(245, 158, 11, 0.16); color: #fbbf24; }
    .badge-innovation { background: rgba(132, 204, 22, 0.16); color: var(--green); }
    [data-theme="light"] .badge-privacy { color: #7e22ce; }
    [data-theme="light"] .badge-comfort { color: #b45309; }

    .date-tag { font-size: 0.75rem; color: var(--muted); }

    .read-link {
      font-size: 0.8rem;
      font-weight: 600;
      color: var(--accent);
      text-decoration: none;
      white-space: nowrap;
    }

    .read-link:hover { text-decoration: underline; }

    .card h3 { margin: 0; font-size: 1.05rem; font-weight: 600; line-height: 1.4; }
    .card h3 a { color: var(--text); text-decoration: none; }
    .card h3 a:hover { color: var(--accent); }

    .summary { margin: 0; color: var(--text-secondary); font-size: 0.92rem; flex-grow: 1; }

    .angle-box {
      background: var(--angle-bg);
      border: 1px solid var(--angle-border);
      border-left: 3px solid var(--green);
      border-radius: 10px;
      padding: 0.75rem 0.9rem;
      margin-top: 0.25rem;
    }

    .angle-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 0.3rem;
    }

    .angle-label {
      font-size: 0.72rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--green);
    }

    .copy-btn {
      background: transparent;
      color: var(--muted);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 0.15rem 0.5rem;
      font-size: 0.72rem;
      font-weight: 500;
      cursor: pointer;
      transition: all 0.15s ease;
    }

    .copy-btn:hover { color: var(--text); border-color: var(--green); }

    .angle-text { margin: 0; font-size: 0.86rem; color: var(--angle-text); line-height: 1.5; }

    .empty-state {
      background: var(--surface);
      border: 1px dashed var(--border);
      border-radius: 14px;
      padding: 2rem;
      text-align: center;
      color: var(--muted);
    }

    footer {
      margin-top: 3rem;
      padding-top: 1.5rem;
      border-top: 1px solid var(--border);
      color: var(--muted);
      font-size: 0.78rem;
      line-height: 1.6;
    }

    .hashtags {
      margin-top: 0.5rem;
      color: var(--accent);
      font-weight: 500;
      word-spacing: 0.25rem;
    }
  </style>
</head>
<body>
  <main>
    <header>
      <div>
        <div class="eyebrow"><span class="dot"></span> V-LAB &middot; Horizon Europe ODEON</div>
        <h1>THERCOM-BRIDGE News Radar</h1>
        <div class="meta">Auto-updated daily &middot; Last refresh: __UPDATED__</div>
      </div>
      <div class="header-actions">
        <button class="theme-btn" id="themeToggle" type="button">Light mode</button>
      </div>
    </header>

    <div class="controls">
      <div class="view-tabs" role="tablist" aria-label="Edition view">
        <button class="view-tab active" data-view="latest" type="button">Latest (__LATEST_COUNT__)</button>
        <button class="view-tab" data-view="archive" type="button">Archive &middot; 30d (__ARCHIVE_COUNT__)</button>
      </div>

      <nav class="filters" aria-label="Filter by content pillar">
        <button class="filter-pill active" data-filter="all" type="button">All Pillars</button>
        <button class="filter-pill" data-filter="interop" type="button">Interoperability</button>
        <button class="filter-pill" data-filter="privacy" type="button">Privacy &amp; Security</button>
        <button class="filter-pill" data-filter="comfort" type="button">Empowerment</button>
        <button class="filter-pill" data-filter="innovation" type="button">Innovation &amp; EU</button>
      </nav>
    </div>

    <div id="view-latest" class="view-panel">
      __LATEST_HTML__
    </div>

    <div id="view-archive" class="view-panel hidden">
      __ARCHIVE_HTML__
    </div>

    <footer>
      <div>
        Funded by the European Union. Views and opinions expressed are however those of the author(s) only
        and do not necessarily reflect those of the European Union. Neither the European Union nor the granting
        authority can be held responsible for them. Horizon Europe Grant agreement N&ordm; 101136128.
      </div>
      <div class="hashtags">
        #ODEON #THERCOM #SmartEnergy #Interoperability #EnergyTransition #SAREF #FederatedLearning #HorizonEurope
      </div>
    </footer>
  </main>

  <script>
    const HASHTAGS = "#ODEON #THERCOM #SmartEnergy #Interoperability #EnergyTransition #SAREF #FederatedLearning #HorizonEurope";
    let activeView = "latest";
    let activeFilter = "all";

    const viewTabs = document.querySelectorAll(".view-tab");
    const pills = document.querySelectorAll(".filter-pill");
    const panels = {
      latest: document.getElementById("view-latest"),
      archive: document.getElementById("view-archive"),
    };

    function applyFilters() {
      const panel = panels[activeView];
      if (activeView === "latest") {
        panel.querySelectorAll(".pillar").forEach((sec) => {
          sec.classList.toggle("hidden", activeFilter !== "all" && sec.dataset.pillar !== activeFilter);
        });
      } else {
        panel.querySelectorAll(".archive-day").forEach((day) => {
          let visibleCount = 0;
          day.querySelectorAll(".card").forEach((card) => {
            const match = activeFilter === "all" || card.dataset.pillar === activeFilter;
            card.classList.toggle("hidden", !match);
            if (match) visibleCount++;
          });
          day.classList.toggle("hidden", visibleCount === 0);
        });
      }
    }

    viewTabs.forEach((tab) => {
      tab.addEventListener("click", () => {
        viewTabs.forEach((t) => t.classList.remove("active"));
        tab.classList.add("active");
        activeView = tab.dataset.view;
        panels.latest.classList.toggle("hidden", activeView !== "latest");
        panels.archive.classList.toggle("hidden", activeView !== "archive");
        applyFilters();
      });
    });

    pills.forEach((pill) => {
      pill.addEventListener("click", () => {
        pills.forEach((p) => p.classList.remove("active"));
        pill.classList.add("active");
        activeFilter = pill.dataset.filter;
        applyFilters();
      });
    });

    // Theme toggle
    const root = document.documentElement;
    const themeBtn = document.getElementById("themeToggle");
    const savedTheme = localStorage.getItem("radar-theme") || "dark";
    root.setAttribute("data-theme", savedTheme);
    themeBtn.textContent = savedTheme === "dark" ? "Light mode" : "Dark mode";

    themeBtn.addEventListener("click", () => {
      const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      localStorage.setItem("radar-theme", next);
      themeBtn.textContent = next === "dark" ? "Light mode" : "Dark mode";
    });

    // Copy LinkedIn angle + hashtags
    function copyAngle(btn) {
      const card = btn.closest(".card");
      const angle = card.querySelector(".angle-text").textContent.trim();
      const link = card.querySelector("h3 a").href;
      navigator.clipboard.writeText(`${angle}\n\n${link}\n\n${HASHTAGS}`).then(() => {
        btn.textContent = "Copied!";
        setTimeout(() => (btn.textContent = "Copy"), 1800);
      });
    }
  </script>
</body>
</html>
"""
    return (
        template.replace("__UPDATED__", updated)
        .replace("__LATEST_COUNT__", str(len(latest_items)))
        .replace("__ARCHIVE_COUNT__", str(len(past_items)))
        .replace("__LATEST_HTML__", latest_html)
        .replace("__ARCHIVE_HTML__", archive_html)
    )


if __name__ == "__main__":
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    raw_archive = load_archive()

    deduped_archive: list[dict] = []
    archived_titles: set[str] = set()
    archived_urls: set[str] = set()
    for item in raw_archive:
        nt = _normalize_title(item.get("title", ""))
        nu = _normalize_url(item.get("url", ""))
        if not nt or nt in archived_titles or (nu and nu in archived_urls):
            continue
        archived_titles.add(nt)
        if nu:
            archived_urls.add(nu)
        deduped_archive.append(item)
    archive = deduped_archive

    raw_news = fetch_news(KEYWORDS, archived_titles, archived_urls)
    new_items = curate_articles(raw_news) if raw_news else []

    for item in new_items:
        nt = _normalize_title(item["title"])
        nu = _normalize_url(item["url"])
        if nt and nt not in archived_titles and (not nu or nu not in archived_urls):
            archived_titles.add(nt)
            if nu:
                archived_urls.add(nu)
            item["date"] = today
            archive.insert(0, item)

    save_archive(archive)

    # Latest tab shows the most recent date that has articles; Archive shows all earlier dates
    if archive:
        latest_date = max(item["date"] for item in archive)
        latest_items = [item for item in archive if item["date"] == latest_date]
        past_items = [item for item in archive if item["date"] != latest_date]
    else:
        latest_items, past_items = [], []

    out_dir = Path("dist")
    out_dir.mkdir(exist_ok=True)
    (out_dir / "index.html").write_text(
        render_page(latest_items, past_items),
        encoding="utf-8",
    )
    print(f"Generated dist/index.html ({len(latest_items)} latest, {len(past_items)} archived).")
