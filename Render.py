from __future__ import annotations

import html
from collections import defaultdict
from typing import Any

from Logic import PILLARS, SCOPE_LABELS, SCOPES, sort_articles


def _esc(val: Any) -> str:
    return html.escape(str(val or ""), quote=True)


def render_card(article: dict[str, Any]) -> str:
    pillar = _esc(article.get("pillar") or PILLARS[0])
    scope_key = str(article.get("scope") or "national").lower()
    if scope_key not in SCOPES:
        scope_key = "national"
    scope_label = _esc(SCOPE_LABELS.get(scope_key, "National"))
    rank = int(article.get("relevance_score") or 3)
    pub_date = _esc(article.get("published_date") or article.get("date") or "")
    title = _esc(article.get("title") or "Untitled")
    url = _esc(article.get("url") or "#")
    source = _esc(article.get("source") or "Source")
    summary = _esc(article.get("summary") or "")
    angle = _esc(article.get("angle") or "")
    copy_payload = _esc(f"{article.get('title', '')} — {article.get('url', '')}")

    return f"""
      <article class="card" data-pillar="{pillar}" data-scope="{scope_key}">
        <div class="meta-top">
          <div class="badges">
            <span class="badge pillar-badge">{pillar}</span>
            <span class="badge scope-badge scope-{_esc(scope_key)}">{scope_label} · {rank}/5</span>
          </div>
          <span class="pub-date">Pub: {pub_date}</span>
        </div>
        <h2 class="card-title"><a href="{url}" target="_blank" rel="noopener noreferrer">{title}</a></h2>
        <p class="summary">{summary}</p>
        <div class="angle"><strong>Angle:</strong> {angle}</div>
        <div class="card-foot">
          <span class="source-name">{source}</span>
          <button type="button" class="copy-btn" data-copy="{copy_payload}">Copy</button>
        </div>
      </article>
    """.strip()


def render_latest_section(latest_articles: list[dict[str, Any]], today_str: str) -> str:
    sorted_latest = sort_articles(latest_articles)
    if not sorted_latest:
        return f"""
        <section id="view-latest" class="view-panel active">
          <div class="empty-box">
            No curated articles recorded for today ({_esc(today_str)}) yet. Earlier items are available in <strong>Archive · 30d</strong>.
          </div>
        </section>
        """.strip()

    cards_html = "\n".join(render_card(a) for a in sorted_latest)
    return f"""
    <section id="view-latest" class="view-panel active">
      <div class="grid">
        {cards_html}
      </div>
    </section>
    """.strip()


def render_archive_section(archive_articles: list[dict[str, Any]]) -> str:
    if not archive_articles:
        return """
        <section id="view-archive" class="view-panel">
          <div class="empty-box">
            No previous-day articles in the 30-day archive yet. Items from earlier runs appear here automatically.
          </div>
        </section>
        """.strip()

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in archive_articles:
        day_key = str(item.get("date") or item.get("published_date") or "Undated")
        grouped[day_key].append(item)

    sections: list[str] = []
    for day_key in sorted(grouped.keys(), reverse=True):
        day_cards = "\n".join(render_card(a) for a in sort_articles(grouped[day_key]))
        sections.append(
            f"""
            <div class="archive-day">
              <h3 class="archive-date-heading">Edition Date: {_esc(day_key)} ({len(grouped[day_key])})</h3>
              <div class="grid">
                {day_cards}
              </div>
            </div>
            """.strip()
        )

    joined = "\n".join(sections)
    return f"""
    <section id="view-archive" class="view-panel">
      {joined}
    </section>
    """.strip()


def render_page(
    latest_articles: list[dict[str, Any]],
    archive_articles: list[dict[str, Any]],
    today_str: str,
    generated_at_str: str,
) -> str:
    pillar_buttons = ['<button type="button" class="pill active" data-pillar="all">All Pillars</button>']
    for p in PILLARS:
        ep = _esc(p)
        pillar_buttons.append(f'<button type="button" class="pill" data-pillar="{ep}">{ep}</button>')

    scope_buttons = ['<button type="button" class="pill active" data-scope="all">All Scopes</button>']
    for s in SCOPES:
        es = _esc(s)
        el = _esc(SCOPE_LABELS[s])
        scope_buttons.append(f'<button type="button" class="pill" data-scope="{es}">{el}</button>')

    latest_section = render_latest_section(latest_articles, today_str)
    archive_section = render_archive_section(archive_articles)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>THERCOM-BRIDGE / ODEON — V-LAB Radar</title>
  <style>
    :root {{
      --bg: #0e131b;
      --surface: #151d29;
      --surface-2: #1c2636;
      --border: #28354a;
      --text: #e9eff7;
      --muted: #95a5bd;
      --accent: #3b82f6;
      --accent-soft: rgba(59, 130, 246, 0.16);
      --scope-global: #38bdf8;
      --scope-eu: #818cf8;
      --scope-nat: #34d399;
      --scope-loc: #fbbf24;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      background: var(--bg);
      color: var(--text);
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      line-height: 1.45;
      padding: 1rem;
    }}
    .wrap {{ max-width: 1160px; margin: 0 auto; }}
    .topbar {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 0.9rem;
      padding-bottom: 0.9rem;
      border-bottom: 1px solid var(--border);
      margin-bottom: 0.9rem;
    }}
    .brand {{ display: flex; align-items: center; gap: 0.75rem; }}
    .vlab-badge {{
      width: 40px;
      height: 40px;
      border-radius: 10px;
      background: linear-gradient(135deg, #1d4ed8, #0284c7);
      color: #ffffff;
      font-weight: 800;
      font-size: 0.82rem;
      letter-spacing: 0.04em;
      display: grid;
      place-items: center;
      flex-shrink: 0;
    }}
    .brand-title {{ font-size: 1.08rem; font-weight: 700; }}
    .brand-sub {{ font-size: 0.78rem; color: var(--muted); }}
    .tabs {{ display: flex; gap: 0.45rem; }}
    .tab {{
      background: var(--surface);
      color: var(--muted);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 0.38rem 0.85rem;
      font-size: 0.8rem;
      cursor: pointer;
    }}
    .tab.active {{
      background: var(--accent-soft);
      color: #dbeafe;
      border-color: var(--accent);
      font-weight: 600;
    }}
    .filters {{
      display: flex;
      flex-direction: column;
      gap: 0.5rem;
      margin-bottom: 1.15rem;
    }}
    .pill-row {{ display: flex; flex-wrap: wrap; gap: 0.4rem; }}
    .pill {{
      background: var(--surface);
      color: var(--muted);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 0.3rem 0.72rem;
      font-size: 0.76rem;
      cursor: pointer;
    }}
    .pill.active {{
      background: var(--accent-soft);
      color: #eff6ff;
      border-color: var(--accent);
      font-weight: 600;
    }}
    .view-panel {{ display: none; }}
    .view-panel.active {{ display: block; }}
    .archive-day {{ margin-bottom: 1.5rem; }}
    .archive-date-heading {{
      font-size: 0.9rem;
      color: var(--muted);
      margin-bottom: 0.65rem;
      padding-bottom: 0.35rem;
      border-bottom: 1px solid var(--border);
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
      gap: 0.95rem;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 1rem;
      display: flex;
      flex-direction: column;
      gap: 0.6rem;
    }}
    .card.hidden-by-filter {{ display: none; }}
    .meta-top {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 0.4rem;
      font-size: 0.74rem;
      color: var(--muted);
    }}
    .badges {{ display: flex; flex-wrap: wrap; gap: 0.35rem; }}
    .badge {{
      border-radius: 999px;
      padding: 0.14rem 0.5rem;
      font-size: 0.7rem;
      font-weight: 600;
      background: var(--surface-2);
      border: 1px solid var(--border);
      color: var(--text);
    }}
    .scope-global {{ color: var(--scope-global); }}
    .scope-eu_regional {{ color: var(--scope-eu); }}
    .scope-national {{ color: var(--scope-nat); }}
    .scope-local {{ color: var(--scope-loc); }}
    .pub-date {{ white-space: nowrap; font-size: 0.72rem; color: var(--muted); }}
    .card-title {{
      font-size: 0.96rem;
      font-weight: 650;
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }}
    .card-title a {{ color: inherit; text-decoration: none; }}
    .card-title a:hover {{ text-decoration: underline; }}
    .summary {{
      font-size: 0.84rem;
      color: #cbd5e1;
      display: -webkit-box;
      -webkit-line-clamp: 3;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }}
    .angle {{
      background: var(--surface-2);
      border-left: 3px solid var(--accent);
      padding: 0.45rem 0.65rem;
      border-radius: 6px;
      font-size: 0.79rem;
      color: var(--muted);
    }}
    .card-foot {{
      margin-top: auto;
      padding-top: 0.35rem;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 0.5rem;
      font-size: 0.75rem;
      color: var(--muted);
    }}
    .copy-btn {{
      background: var(--surface-2);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 0.24rem 0.55rem;
      font-size: 0.74rem;
      cursor: pointer;
    }}
    .empty-box {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 1.25rem;
      color: var(--muted);
      font-size: 0.88rem;
    }}
    .footer {{
      margin-top: 1.5rem;
      padding-top: 0.8rem;
      border-top: 1px solid var(--border);
      font-size: 0.75rem;
      color: var(--muted);
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      gap: 0.5rem;
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <header class="topbar">
      <div class="brand">
        <div class="vlab-badge">V-LAB</div>
        <div>
          <div class="brand-title">THERCOM-BRIDGE / ODEON Radar</div>
          <div class="brand-sub">Edition {_esc(today_str)} · Updated {_esc(generated_at_str)}</div>
        </div>
      </div>
      <div class="tabs">
        <button type="button" class="tab active" data-view="latest">Latest</button>
        <button type="button" class="tab" data-view="archive">Archive · 30d</button>
      </div>
    </header>

    <div class="filters">
      <div class="pill-row" id="pillarFilter">
        {''.join(pillar_buttons)}
      </div>
      <div class="pill-row" id="scopeFilter">
        {''.join(scope_buttons)}
      </div>
    </div>

    {latest_section}
    {archive_section}

    <footer class="footer">
      <span>THERCOM-BRIDGE / ODEON · V-LAB</span>
      <span>Scope: Global · EU / Regional · National · Local</span>
    </footer>
  </div>

  <script>
    let activePillar = "all";
    let activeScope = "all";

    function applyCardFilters() {{
      document.querySelectorAll(".card").forEach((card) => {{
        const pOk = activePillar === "all" || card.dataset.pillar === activePillar;
        const sOk = activeScope === "all" || card.dataset.scope === activeScope;
        card.classList.toggle("hidden-by-filter", !(pOk && sOk));
      }});
    }}

    document.querySelectorAll(".tab").forEach((tab) => {{
      tab.addEventListener("click", () => {{
        document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
        tab.classList.add("active");
        const target = tab.dataset.view;
        document.getElementById("view-latest").classList.toggle("active", target === "latest");
        document.getElementById("view-archive").classList.toggle("active", target === "archive");
      }});
    }});

    document.querySelectorAll("#pillarFilter .pill").forEach((btn) => {{
      btn.addEventListener("click", () => {{
        document.querySelectorAll("#pillarFilter .pill").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        activePillar = btn.dataset.pillar;
        applyCardFilters();
      }});
    }});

    document.querySelectorAll("#scopeFilter .pill").forEach((btn) => {{
      btn.addEventListener("click", () => {{
        document.querySelectorAll("#scopeFilter .pill").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        activeScope = btn.dataset.scope;
        applyCardFilters();
      }});
    }});

    document.querySelectorAll(".copy-btn").forEach((btn) => {{
      btn.addEventListener("click", async () => {{
        const text = btn.dataset.copy || "";
        try {{
          await navigator.clipboard.writeText(text);
        }} catch (_) {{}}
        const prev = btn.textContent;
        btn.textContent = "Copied!";
        setTimeout(() => {{ btn.textContent = prev; }}, 1200);
      }});
    }});
  </script>
</body>
</html>
"""
