import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import feedparser
from google import genai

# Mapped to the 4 ODEON / THERCOM-BRIDGE Content Pillars
KEYWORDS = [
    '"SAREF" OR "SAREF4ENER"',
    '"smart home" interoperability energy (EU OR Europe OR UK)',
    '"heat pump" OR "smart thermostat" interoperability (EU OR UK OR Europe)',
    '"smart home" ("data privacy" OR "data sovereignty") (EU OR UK OR GDPR)',
    '"privacy by design" (energy OR IoT) (EU OR UK)',
    'residential ("energy flexibility" OR "demand response") (EU OR UK OR Europe)',
    '"bidirectional" (V2G OR "home energy") (EU OR UK OR Europe)',
    '"federated learning" (energy OR "smart grid")',
    '"Horizon Europe" ("smart energy" OR "energy transition" OR "smart buildings")',
    '"open source" ("smart energy" OR "home energy") (EU OR Europe OR UK)',
    '"ODEON" ("Horizon Europe" OR energy)',
    '(site:euractiv.com OR site:smart-energy.com) (flexibility OR "smart home" OR "heat pump" OR interoperability)',
]

MAX_ARTICLES_PER_KEYWORD = 4


def fetch_news(keywords: list[str]) -> str:
    sections = []
    seen_titles = set()

    for kw in keywords:
        url = (
            f"https://news.google.com/rss/search?"
            f"q={quote(kw)}+when:2d&hl=en-GB&gl=GB&ceid=GB:en"
        )
        feed = feedparser.parse(url)
        items = []
        for entry in feed.entries[:MAX_ARTICLES_PER_KEYWORD]:
            if entry.title not in seen_titles:
                seen_titles.add(entry.title)
                items.append(f"- {entry.title} | {entry.link}")
        if items:
            sections.append(f"### Query: {kw}\n" + "\n".join(items))

    return "\n\n".join(sections)


def build_html_digest(raw_news: str) -> str:
    client = genai.Client()  # Reads GEMINI_API_KEY from environment
    prompt = f"""You are the communications editor for V-LAB's THERCOM-BRIDGE / ODEON smart-energy project.
Using ONLY the headlines and links below, produce clean HTML fragments (NO <html>, <head>, <body>, or markdown code fences).

Group the most relevant stories into these 4 pillars (omit any pillar with no relevant stories).
Do NOT add numbers like "1." or "2." to the headings.

Use this EXACT HTML structure for each non-empty pillar:
<section class="pillar" data-pillar="PILLAR_KEY">
  <div class="pillar-header">
    <h2>PILLAR_TITLE</h2>
  </div>
  <div class="grid">
    <article class="card">
      <div class="card-top">
        <span class="badge badge-PILLAR_KEY">PILLAR_SHORT</span>
        <a class="read-link" href="URL" target="_blank" rel="noopener">Read article &#8599;</a>
      </div>
      <h3><a href="URL" target="_blank" rel="noopener">Headline</a></h3>
      <p class="summary">1-2 sentence summary of why it matters.</p>
      <div class="angle-box">
        <div class="angle-header">
          <span class="angle-label">LinkedIn / Newsjacking Angle</span>
          <button class="copy-btn" type="button" onclick="copyAngle(this)">Copy</button>
        </div>
        <p class="angle-text">One sharp sentence on how V-LAB can connect this to THERCOM-BRIDGE.</p>
      </div>
    </article>
  </div>
</section>

Allowed PILLAR_KEY, PILLAR_TITLE, and PILLAR_SHORT values:
- PILLAR_KEY: "interop" | PILLAR_TITLE: "Interoperability & Standards" | PILLAR_SHORT: "Interoperability"
- PILLAR_KEY: "privacy" | PILLAR_TITLE: "Privacy & Security" | PILLAR_SHORT: "Privacy"
- PILLAR_KEY: "comfort" | PILLAR_TITLE: "Comfort & Empowerment" | PILLAR_SHORT: "Empowerment"
- PILLAR_KEY: "innovation" | PILLAR_TITLE: "Innovation, Open Source & EU Policy" | PILLAR_SHORT: "Innovation & EU"

Rules:
- Keep only the top 10-12 most relevant stories total.
- Skip duplicate or off-topic stories.
- Preserve the exact URLs provided in both the Read article link and the headline link.

Articles from the last 48 hours:
{raw_news}
"""
    response = client.models.generate_content(
        model="gemini-3.8-flash",
        contents=prompt,
    )
    html_body = response.text.strip()
    for fence in ("```html", "```"):
        html_body = html_body.replace(fence, "")
    return html_body.strip()


def render_page(body_html: str) -> str:
    updated = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>THERCOM-BRIDGE / ODEON — News Radar</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <style>
    :root {{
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
    }}

    [data-theme="light"] {{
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
    }}

    * {{ box-sizing: border-box; }}

    body {{
      font-family: "Inter", system-ui, -apple-system, sans-serif;
      background-color: var(--bg);
      background-image: var(--bg-glow);
      background-attachment: fixed;
      color: var(--text);
      margin: 0;
      padding: 2.25rem 1.25rem 3.5rem;
      line-height: 1.6;
      transition: background-color 0.2s ease, color 0.2s ease;
    }}

    main {{
      max-width: 1100px;
      margin: 0 auto;
    }}

    header {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: flex-start;
      gap: 1rem;
      padding-bottom: 1.5rem;
      margin-bottom: 1.5rem;
      border-bottom: 1px solid var(--border);
    }}

    .eyebrow {{
      display: inline-flex;
      align-items: center;
      gap: 0.45rem;
      font-size: 0.75rem;
      font-weight: 600;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: var(--green);
      margin-bottom: 0.4rem;
    }}

    .dot {{
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: var(--green);
      box-shadow: 0 0 8px var(--green);
    }}

    h1 {{
      margin: 0;
      font-size: clamp(1.6rem, 3vw, 2.2rem);
      font-weight: 700;
      letter-spacing: -0.025em;
      line-height: 1.2;
    }}

    .meta {{
      margin-top: 0.45rem;
      color: var(--muted);
      font-size: 0.875rem;
    }}

    .theme-btn {{
      background: var(--surface);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 0.45rem 0.9rem;
      font-size: 0.82rem;
      font-weight: 500;
      cursor: pointer;
      transition: border-color 0.2s ease, transform 0.15s ease;
    }}

    .theme-btn:hover {{
      border-color: var(--border-hover);
      transform: translateY(-1px);
    }}

    .filters {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem;
      margin-bottom: 2rem;
    }}

    .filter-pill {{
      background: var(--pill-bg);
      color: var(--text-secondary);
      border: 1px solid transparent;
      border-radius: 999px;
      padding: 0.42rem 0.95rem;
      font-size: 0.84rem;
      font-weight: 500;
      cursor: pointer;
      transition: all 0.15s ease;
    }}

    .filter-pill:hover {{
      border-color: var(--border-hover);
    }}

    .filter-pill.active {{
      background: var(--pill-active-bg);
      color: var(--pill-active-text);
      font-weight: 600;
    }}

    .pillar {{
      margin-bottom: 2.5rem;
    }}

    .pillar.hidden {{
      display: none;
    }}

    .pillar-header {{
      display: flex;
      align-items: center;
      margin-bottom: 1rem;
    }}

    .pillar-header h2 {{
      margin: 0;
      font-size: 1.2rem;
      font-weight: 700;
      color: var(--text);
      border-left: 4px solid var(--green);
      padding-left: 0.75rem;
      letter-spacing: -0.01em;
    }}

    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(340px, 1fr));
      gap: 1.15rem;
    }}

    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 1.25rem;
      display: flex;
      flex-direction: column;
      gap: 0.75rem;
      box-shadow: var(--shadow);
      transition: transform 0.18s ease, border-color 0.18s ease, background-color 0.18s ease;
    }}

    .card:hover {{
      transform: translateY(-3px);
      border-color: var(--border-hover);
      background: var(--surface-hover);
    }}

    .card-top {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 0.5rem;
    }}

    .badge {{
      font-size: 0.72rem;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      padding: 0.22rem 0.6rem;
      border-radius: 999px;
      background: rgba(56, 189, 248, 0.14);
      color: var(--accent);
    }}

    .badge-privacy {{ background: rgba(168, 85, 247, 0.16); color: #c084fc; }}
    .badge-comfort {{ background: rgba(245, 158, 11, 0.16); color: #fbbf24; }}
    .badge-innovation {{ background: rgba(132, 204, 22, 0.16); color: var(--green); }}
    [data-theme="light"] .badge-privacy {{ color: #7e22ce; }}
    [data-theme="light"] .badge-comfort {{ color: #b45309; }}

    .read-link {{
      font-size: 0.8rem;
      font-weight: 600;
      color: var(--accent);
      text-decoration: none;
      white-space: nowrap;
    }}

    .read-link:hover {{
      text-decoration: underline;
    }}

    .card h3 {{
      margin: 0;
      font-size: 1.05rem;
      font-weight: 600;
      line-height: 1.4;
    }}

    .card h3 a {{
      color: var(--text);
      text-decoration: none;
    }}

    .card h3 a:hover {{
      color: var(--accent);
    }}

    .summary {{
      margin: 0;
      color: var(--text-secondary);
      font-size: 0.92rem;
      flex-grow: 1;
    }}

    .angle-box {{
      background: var(--angle-bg);
      border: 1px solid var(--angle-border);
      border-left: 3px solid var(--green);
      border-radius: 10px;
      padding: 0.75rem 0.9rem;
      margin-top: 0.25rem;
    }}

    .angle-header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 0.3rem;
    }}

    .angle-label {{
      font-size: 0.72rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--green);
    }}

    .copy-btn {{
      background: transparent;
      color: var(--muted);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 0.15rem 0.5rem;
      font-size: 0.72rem;
      font-weight: 500;
      cursor: pointer;
      transition: all 0.15s ease;
    }}

    .copy-btn:hover {{
      color: var(--text);
      border-color: var(--green);
    }}

    .angle-text {{
      margin: 0;
      font-size: 0.86rem;
      color: var(--angle-text);
      line-height: 1.5;
    }}

    .empty-state {{
      background: var(--surface);
      border: 1px dashed var(--border);
      border-radius: 14px;
      padding: 2rem;
      text-align: center;
      color: var(--muted);
    }}

    footer {{
      margin-top: 3rem;
      padding-top: 1.5rem;
      border-top: 1px solid var(--border);
      color: var(--muted);
      font-size: 0.78rem;
      line-height: 1.6;
    }}

    .hashtags {{
      margin-top: 0.5rem;
      color: var(--accent);
      font-weight: 500;
      word-spacing: 0.25rem;
    }}
  </style>
</head>
<body>
  <main>
    <header>
      <div>
        <div class="eyebrow"><span class="dot"></span> V-LAB &middot; Horizon Europe ODEON</div>
        <h1>THERCOM-BRIDGE News Radar</h1>
        <div class="meta">Auto-updated daily &middot; Last refresh: {updated}</div>
      </div>
      <button class="theme-btn" id="themeToggle" type="button">Light mode</button>
    </header>

    <nav class="filters" aria-label="Filter by content pillar">
      <button class="filter-pill active" data-filter="all" type="button">All Pillars</button>
      <button class="filter-pill" data-filter="interop" type="button">Interoperability &amp; Standards</button>
      <button class="filter-pill" data-filter="privacy" type="button">Privacy &amp; Security</button>
      <button class="filter-pill" data-filter="comfort" type="button">Comfort &amp; Empowerment</button>
      <button class="filter-pill" data-filter="innovation" type="button">Innovation &amp; EU Policy</button>
    </nav>

    {body_html}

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

    // Filter pills
    const pills = document.querySelectorAll(".filter-pill");
    const sections = document.querySelectorAll(".pillar");
    pills.forEach((pill) => {{
      pill.addEventListener("click", () => {{
        pills.forEach((p) => p.classList.remove("active"));
        pill.classList.add("active");
        const target = pill.dataset.filter;
        sections.forEach((sec) => {{
          sec.classList.toggle("hidden", target !== "all" && sec.dataset.pillar !== target);
        }});
      }});
    }});

    // Hide filter buttons for pillars that have no articles this cycle
    pills.forEach((pill) => {{
      const key = pill.dataset.filter;
      if (key !== "all" && !document.querySelector(`.pillar[data-pillar="${{key}}"]`)) {{
        pill.style.display = "none";
      }}
    }});

    // Theme toggle
    const root = document.documentElement;
    const themeBtn = document.getElementById("themeToggle");
    const savedTheme = localStorage.getItem("radar-theme") || "dark";
    root.setAttribute("data-theme", savedTheme);
    themeBtn.textContent = savedTheme === "dark" ? "Light mode" : "Dark mode";

    themeBtn.addEventListener("click", () => {{
      const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      localStorage.setItem("radar-theme", next);
      themeBtn.textContent = next === "dark" ? "Light mode" : "Dark mode";
    }});

    // Copy LinkedIn angle + hashtags
    function copyAngle(btn) {{
      const card = btn.closest(".card");
      const angle = card.querySelector(".angle-text").textContent.trim();
      const link = card.querySelector("h3 a").href;
      navigator.clipboard.writeText(`${{angle}}\\n\\n${{link}}\\n\\n${{HASHTAGS}}`).then(() => {{
        btn.textContent = "Copied!";
        setTimeout(() => (btn.textContent = "Copy"), 1800);
      }});
    }}
  </script>
</body>
</html>
"""


if __name__ == "__main__":
    news = fetch_news(KEYWORDS)
    out_dir = Path("dist")
    out_dir.mkdir(exist_ok=True)

    if not news:
        body = '<div class="empty-state">No new matching articles were found in the last 48 hours.</div>'
    else:
        body = build_html_digest(news)

    (out_dir / "index.html").write_text(render_page(body), encoding="utf-8")
    print("Generated dist/index.html successfully.")
