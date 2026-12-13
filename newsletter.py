import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import feedparser
from google import genai

# Mapped to the 4 ODEON / THERCOM-BRIDGE Content Pillars
KEYWORDS = [
    '"SAREF" OR "SAREF4ENER"',
    '"smart home" interoperability energy',
    '"heat pump" OR "smart thermostat" interoperability',
    '"smart home" "data privacy" OR "data sovereignty"',
    '"privacy by design" energy OR IoT',
    'residential "energy flexibility" OR "demand response"',
    '"bidirectional" home energy',
    '"federated learning" energy OR "smart grid"',
    '"Horizon Europe" "smart energy" OR "energy transition"',
    '"open source" "smart energy" OR "home energy"',
    '"ODEON" "Horizon Europe" OR energy',
]

MAX_ARTICLES_PER_KEYWORD = 4


def fetch_news(keywords: list[str]) -> str:
    sections = []
    seen_titles = set()

    for kw in keywords:
        url = (
            f"https://news.google.com/rss/search?"
            f"q={quote(kw)}+when:2d&hl=en-US&gl=US&ceid=US:en"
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

Group the most relevant stories into these 4 sections (omit any section with no relevant stories):
1. Interoperability & Standards (SAREF, cloud-edge, connected devices)
2. Privacy & Security (edge processing, data sovereignty, consent)
3. Comfort & Empowerment (flexibility, demand response, bidirectional control)
4. Innovation, Open Source & EU Policy (Federated Learning, Horizon Europe, open source)

For each story, output:
<article class="card">
  <h3><a href="URL" target="_blank" rel="noopener">Headline</a></h3>
  <p>1-2 sentence summary of why it matters.</p>
  <p class="angle"><strong>LinkedIn / Newsjacking Angle:</strong> One sentence on how V-LAB can connect this to THERCOM-BRIDGE.</p>
</article>

Rules:
- Keep only the top 10-12 most relevant stories total.
- Skip duplicate or off-topic stories.
- Preserve the exact URLs provided.

Articles from the last 48 hours:
{raw_news}
"""
    response = client.models.generate_content(
        model="gemini-3.8-flash",
        contents=prompt,
    )
    html_body = response.text.strip()
    # Strip accidental markdown fences if the model adds them
    for fence in ("```html", "```"):
        html_body = html_body.replace(fence, "")
    return html_body.strip()


def render_page(body_html: str) -> str:
    updated = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>THERCOM-BRIDGE / ODEON — News Radar</title>
  <style>
    :root {{ --bg: #0f172a; --card: #1e293b; --text: #f1f5f9; --muted: #94a3b8; --accent: #38bdf8; --green: #84cc16; }}
    body {{ font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); margin: 0; padding: 2rem 1rem; line-height: 1.6; }}
    main {{ max-width: 860px; margin: 0 auto; }}
    header {{ border-bottom: 1px solid #334155; padding-bottom: 1rem; margin-bottom: 2rem; }}
    h1 {{ margin: 0 0 0.25rem; font-size: 1.75rem; }}
    .meta {{ color: var(--muted); font-size: 0.9rem; }}
    h2 {{ color: var(--accent); margin-top: 2rem; border-left: 4px solid var(--green); padding-left: 0.75rem; }}
    .card {{ background: var(--card); border-radius: 10px; padding: 1.1rem 1.25rem; margin-bottom: 1rem; border: 1px solid #334155; }}
    .card h3 {{ margin: 0 0 0.4rem; font-size: 1.05rem; }}
    .card a {{ color: #e2e8f0; text-decoration: none; }}
    .card a:hover {{ color: var(--accent); text-decoration: underline; }}
    .card p {{ margin: 0.35rem 0; color: #cbd5e1; font-size: 0.95rem; }}
    .angle {{ color: #bef264 !important; font-size: 0.9rem !important; margin-top: 0.6rem !important; }}
  </style>
</head>
<body>
  <main>
    <header>
      <h1>THERCOM-BRIDGE / ODEON News Radar</h1>
      <div class="meta">Auto-updated every 2 days &middot; Last refresh: {updated}</div>
    </header>
    {body_html}
  </main>
</body>
</html>
"""


if __name__ == "__main__":
    news = fetch_news(KEYWORDS)
    out_dir = Path("dist")
    out_dir.mkdir(exist_ok=True)

    if not news:
        body = "<p>No new matching articles were found in the last 48 hours.</p>"
    else:
        body = build_html_digest(news)

    (out_dir / "index.html").write_text(render_page(body), encoding="utf-8")
    print("Generated dist/index.html successfully.")
