"""
Crawlable, server-rendered pages for the food price site.

Adds these routes to the Flask server behind Dash:
    /                  home page: all items, latest price, change vs. a year ago
    /prices/<slug>     one page per item with an auto-written summary, chart, table
    /about-the-data    sources, method, and a list of missing months
    /sitemap.xml, /robots.txt

All text is computed from data/prices.csv, so pages update whenever the data does.
"""
import html as _html
import os
from datetime import date

import pandas as pd
import plotly.graph_objects as go
from flask import Response, abort

SITE_URL = os.environ.get(
    "SITE_URL", "https://food-price-tracker-g81i.onrender.com"
).rstrip("/")  # change (or set SITE_URL on Render) if you move to a custom domain
SITE_NAME = "Food Price Tracker"
# Google Search Console HTML-tag verification: set GSC_VERIFICATION on Render to the
# "content" value Google gives you (leave unset until then).
GSC_TOKEN = os.environ.get("GSC_VERIFICATION", "")

# BLS item name -> (url slug, page name, what the series measures)
PAGES = {
    "Eggs, grade A large": ("eggs", "Egg Prices", "Grade A large eggs"),
    "Ground beef, 100%": ("ground-beef", "Ground Beef Prices", "100% ground beef"),
    "Coffee, ground roast": ("coffee", "Coffee Prices", "100% ground roast coffee"),
    "Milk, whole": ("milk", "Milk Prices", "fresh whole milk"),
    "Bread, white": ("bread", "Bread Prices", "white bread"),
    "Bananas": ("bananas", "Banana Prices", "bananas"),
    "Chicken breast, boneless": ("chicken-breast", "Chicken Breast Prices", "boneless chicken breast"),
    "Bacon, sliced": ("bacon", "Bacon Prices", "sliced bacon"),
    "Tomatoes, field grown": ("tomatoes", "Tomato Prices", "field-grown tomatoes"),
    "Flour, white": ("flour", "Flour Prices", "white all-purpose flour"),
}

# Your own short, human-written context for a page, keyed by slug. Pages with real
# context are more useful (and more original) than pages with only auto-generated
# numbers. These go stale, so re-read them every few months and update the date.
NOTES: dict[str, str] = {
    "eggs": (
        "Egg prices hit a record in March 2025 after avian flu wiped out tens of millions of "
        "laying hens. They fell sharply afterward as flocks were rebuilt, more egg-type chicks "
        "were hatched, and the U.S. temporarily imported more eggs. The flu itself has not gone "
        "away, so new outbreaks at large egg farms remain the main risk for another price spike. "
        "(Context as of December 2026; sources: NPR and AP reporting from March and April 2026.)"
    ),
    "ground-beef": (
        "Ground beef has been setting record prices through 2026. The U.S. cattle herd is at its "
        "smallest in decades after years of drought and high costs, and rebuilding it takes years "
        "because breeding herds have to be raised first. The New World screwworm has also disrupted "
        "cattle imports from Mexico. In a December 2026 Fortune report, one economist put a lasting "
        "drop in retail beef prices at 2028 at the earliest. "
        "(Context as of December 2026; sources: Fortune, Bloomberg, and AP reporting.)"
    ),
    "coffee": (
        "Retail coffee prices climbed sharply through 2025 and into 2026 after bad weather in Brazil "
        "and Vietnam cut supply, and U.S. tariffs on major coffee-producing countries added pressure "
        "for a time (some were rolled back in November 2025). Shelf prices lag the bean market by "
        "many months because roasters buy ahead, so cheaper beans do not show up in stores right away. "
        "(Context as of December 2026; sources: International Coffee Organization and news reporting.)"
    ),
}


# ---------- small helpers ----------
def esc(x) -> str:
    return _html.escape(str(x))


def money(x: float) -> str:
    return f"${x:,.2f}"


def mon(d: pd.Timestamp) -> str:
    return d.strftime("%b %Y")


def pct_text(latest: float, ref: float) -> str:
    p = (latest / ref - 1) * 100
    if abs(p) < 0.05:
        return "essentially unchanged"
    return f"{'up' if p > 0 else 'down'} {abs(p):.1f}%"


def info(item: str):
    if item in PAGES:
        return PAGES[item]
    slug = "".join(c if c.isalnum() else "-" for c in item.lower()).strip("-")
    return (slug, f"{item} Prices", item.lower())


def nearest(s: pd.Series, target: pd.Timestamp, tol: int = 2):
    """Closest available month to target within +/- tol months, or None."""
    c = s[(s.index >= target - pd.DateOffset(months=tol)) & (s.index <= target + pd.DateOffset(months=tol))]
    if c.empty:
        return None
    d = min(c.index, key=lambda x: abs((x - target).days))
    return d, float(c[d])


def month_ranges(dates) -> str:
    dates = sorted(dates)
    runs, start, prev = [], None, None
    for d in dates:
        if start is None:
            start = prev = d
        elif (d.year * 12 + d.month) - (prev.year * 12 + prev.month) == 1:
            prev = d
        else:
            runs.append((start, prev))
            start = prev = d
    if start is not None:
        runs.append((start, prev))
    return ", ".join(mon(a) if a == b else f"{mon(a)} – {mon(b)}" for a, b in runs)


def stats(df: pd.DataFrame, item: str) -> dict:
    g = df[df["item"] == item]
    s = g.dropna(subset=["price"]).set_index("date")["price"].sort_index()
    latest_d, latest = s.index[-1], float(s.iloc[-1])
    return {
        "g": g, "s": s, "unit": g["unit"].iloc[0], "series_id": g["series_id"].iloc[0],
        "latest_d": latest_d, "latest": latest,
        "yoy_target": latest_d - pd.DateOffset(years=1),
        "yoy": nearest(s, latest_d - pd.DateOffset(years=1)),
        "five": nearest(s, latest_d - pd.DateOffset(years=5)),
        "first_d": s.index[0], "first": float(s.iloc[0]),
        "high_d": s.idxmax(), "high": float(s.max()),
        "low_d": s.idxmin(), "low": float(s.min()),
        "avg12": float(s[s.index > latest_d - pd.DateOffset(months=12)].mean()),
    }


# ---------- shared layout ----------
CSS = """
body{font-family:system-ui,-apple-system,sans-serif;max-width:860px;margin:0 auto;padding:16px 20px;color:#1a1a1a;line-height:1.6}
nav a{margin-right:16px;text-decoration:none;color:#0b5cad}
nav{padding:8px 0 16px;border-bottom:1px solid #ddd;margin-bottom:20px}
table{border-collapse:collapse;width:100%;margin:12px 0}
th,td{text-align:left;padding:6px 10px;border-bottom:1px solid #eee}
th{background:#f6f6f6}
.up{color:#b3261e}.down{color:#1b7f3b}.muted{color:#666;font-size:.9em}
footer{margin-top:40px;padding-top:12px;border-top:1px solid #ddd}
"""


def layout(title: str, desc: str, path: str, body: str) -> str:
    gsc = (f'<meta name="google-site-verification" content="{esc(GSC_TOKEN)}">'
           if GSC_TOKEN else "")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
{gsc}
<link rel="canonical" href="{SITE_URL}{path}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:type" content="website">
<style>{CSS}</style></head>
<body>
<nav><a href="/"><b>{SITE_NAME}</b></a><a href="/tracker/">Interactive chart</a><a href="/about-the-data">About the data</a></nav>
<main>{body}</main>
<footer class="muted">Data: U.S. Bureau of Labor Statistics, Average Retail Food Prices (U.S. city average).
This site is not affiliated with or endorsed by BLS. <a href="/about-the-data">Method and data gaps</a>.</footer>
</body></html>"""


# ---------- registration ----------
def register(server, df: pd.DataFrame):
    items = sorted(df["item"].unique(), key=lambda i: info(i)[1])
    by_slug = {info(i)[0]: i for i in items}
    latest_all = df.dropna(subset=["price"])["date"].max()

    def related_links(skip=None) -> str:
        links = "".join(
            f'<li><a href="/prices/{info(i)[0]}">{esc(info(i)[1])}</a></li>'
            for i in items if info(i)[0] != skip
        )
        return f"<h2>More food prices</h2><ul>{links}</ul>"

    @server.route("/")
    def site_home():
        rows = ""
        for i in items:
            st = stats(df, i)
            slug, name, _ = info(i)
            if st["yoy"]:
                p = (st["latest"] / st["yoy"][1] - 1) * 100
                cls = "up" if p > 0 else "down"
                chg = f'<span class="{cls}">{p:+.1f}%</span>'
            else:
                chg = "n/a"
            rows += (f'<tr><td><a href="/prices/{slug}">{esc(name)}</a></td>'
                     f'<td>{money(st["latest"])} {esc(st["unit"])}</td><td>{chg}</td></tr>')
        body = f"""
<h1>U.S. Food Prices: Latest Averages and Price History</h1>
<p>Current U.S. average retail prices for everyday groceries, with history back to
{mon(df['date'].min())}. Latest data: <b>{latest_all.strftime('%B %Y')}</b>. Prices come from the
Bureau of Labor Statistics and are checked for updates every week.</p>
<table><tr><th>Item</th><th>Latest average price</th><th>Change vs. a year ago</th></tr>{rows}</table>
<p class="muted">Where a month is missing from the BLS data, the year-ago comparison uses the
nearest available month. <a href="/about-the-data">Details</a>.</p>
<p><a href="/tracker/">Compare items on the interactive chart &rarr;</a></p>"""
        return layout(f"U.S. Food Prices: Latest Averages and History | {SITE_NAME}",
                      f"Latest U.S. average prices for eggs, beef, coffee, milk and more, "
                      f"with history since {df['date'].min().year}. Data from the BLS.",
                      "/", body)

    @server.route("/prices/<slug>")
    def site_item(slug):
        item = by_slug.get(slug)
        if item is None:
            abort(404)
        st = stats(df, item)
        _, name, what = info(item)
        unit, latest, latest_d = st["unit"], st["latest"], st["latest_d"]

        # auto-written summary (all numbers come from the data)
        parts = [f"In {latest_d.strftime('%B %Y')}, the average U.S. retail price of {what} was "
                 f"<b>{money(latest)} {esc(unit)}</b>."]
        if st["yoy"]:
            d, p = st["yoy"]
            s = f"That is {pct_text(latest, p)} from {money(p)} in {mon(d)}"
            if d != st["yoy_target"]:
                s += (f" (the nearest month with data, because BLS has no figure for "
                      f"{mon(st['yoy_target'])})")
            parts.append(s + ".")
        if st["five"]:
            d, p = st["five"]
            parts.append(f"Five years earlier ({mon(d)}) it was {money(p)}, so the price is "
                         f"{pct_text(latest, p)} over five years.")
        parts.append(
            f"Since {mon(st['first_d'])}, the lowest recorded average was {money(st['low'])} "
            f"({mon(st['low_d'])}) and the highest was {money(st['high'])} ({mon(st['high_d'])}). "
            + ("The latest price is the highest on record." if latest >= st['high']
               else f"The latest price is {abs((latest / st['high'] - 1) * 100):.1f}% below that peak.")
        )
        summary = " ".join(parts)

        facts = [("Latest", f"{money(latest)} ({mon(latest_d)})")]
        if st["yoy"]:
            facts.append(("A year earlier", f"{money(st['yoy'][1])} ({mon(st['yoy'][0])})"))
        if st["five"]:
            facts.append(("Five years earlier", f"{money(st['five'][1])} ({mon(st['five'][0])})"))
        facts += [("12-month average", money(st["avg12"])),
                  ("Record high", f"{money(st['high'])} ({mon(st['high_d'])})"),
                  ("Record low", f"{money(st['low'])} ({mon(st['low_d'])})")]
        facts_html = "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in facts)

        g = st["g"]
        fig = go.Figure(go.Scatter(
            x=g["date"], y=g["price"], mode="lines", connectgaps=False,
            hovertemplate="%{x|%b %Y}: $%{y:.2f}<extra></extra>"))
        fig.update_layout(template="plotly_white", height=380, margin=dict(t=10, r=10, l=50, b=40),
                          yaxis_title=f"$ {unit}")
        chart = fig.to_html(full_html=False, include_plotlyjs="cdn",
                            config={"displayModeBar": False, "responsive": True})

        recent = g.tail(12).iloc[::-1]
        recent_rows = "".join(
            f"<tr><td>{mon(r.date)}</td><td>"
            f"{money(r.price) if pd.notna(r.price) else '<span class=muted>No BLS data</span>'}</td></tr>"
            for r in recent.itertuples())

        note = f"<h2>Context</h2><p>{esc(NOTES[slug])}</p>" if slug in NOTES else ""
        body = f"""
<h1>{esc(name)}: {money(latest)} {esc(unit)} ({mon(latest_d)})</h1>
<p>{summary}</p>
<table>{facts_html}</table>
<h2>{esc(name)} history since {st['first_d'].year}</h2>
{chart}
<p class="muted">Gaps in the line are months with no BLS data.</p>
{note}
<h2>Last 12 months</h2>
<table><tr><th>Month</th><th>Average price {esc(unit)}</th></tr>{recent_rows}</table>
<p class="muted">Series {esc(st['series_id'])}: U.S. city average, {esc(what)}, {esc(unit)}.
Averages across U.S. cities, not the price at any one store.</p>
<p><a href="/tracker/">Compare with other items on the interactive chart &rarr;</a></p>
{related_links(skip=slug)}"""
        title = f"{name}: {money(latest)} {unit} ({mon(latest_d)}) | {SITE_NAME}"
        desc = (f"{name}: the U.S. average was {money(latest)} {unit} in {latest_d.strftime('%B %Y')}. "
                f"See the price history back to {st['first_d'].year}, year-over-year change, and record highs and lows.")
        return layout(title, desc, f"/prices/{slug}", body)

    @server.route("/about-the-data")
    def site_about():
        rows = ""
        for i in items:
            st = stats(df, i)
            missing = st["g"][st["g"]["price"].isna()]["date"]
            rows += (f"<tr><td><a href=\"/prices/{info(i)[0]}\">{esc(info(i)[1])}</a></td>"
                     f"<td>{esc(st['series_id'])}</td>"
                     f"<td>{month_ranges(missing) if len(missing) else 'None'}</td></tr>")
        body = f"""
<h1>About the Data</h1>
<h2>Source</h2>
<p>All prices come from the U.S. Bureau of Labor Statistics (BLS) Average Price Data, which is
collected as part of the Consumer Price Index program. Each figure is a monthly national
(U.S. city average) retail price for a specific item and unit.
See the <a href="https://www.bls.gov/cpi/">BLS CPI program</a> for the official methodology.</p>
<h2>How this site updates</h2>
<p>An automated job checks the BLS API every week and refreshes the data. BLS publishes
new monthly figures once a month, so most weekly checks find nothing new. The latest data
currently shown is <b>{latest_all.strftime('%B %Y')}</b>.</p>
<h2>What the numbers mean</h2>
<p>These are national averages, not the price at your local store, and not adjusted for
inflation. Price changes shown as percentages compare the latest month with the same month a
year earlier (or the nearest month with data).</p>
<h2>Missing months</h2>
<p>BLS has no figure for some months, for example October 2025, when federal data collection
was disrupted by the government shutdown. We never fill gaps with estimates. Charts show a
break in the line, and year-over-year comparisons use the nearest available month and say so.</p>
<table><tr><th>Item</th><th>BLS series</th><th>Months with no data</th></tr>{rows}</table>
<p class="muted">This site is not affiliated with or endorsed by BLS. Nothing here is financial,
nutrition, or purchasing advice.</p>"""
        return layout(f"About the Data: Sources, Method, Gaps | {SITE_NAME}",
                      "Where the food price data comes from (BLS), how often it updates, and which months are missing.",
                      "/about-the-data", body)

    @server.route("/sitemap.xml")
    def site_sitemap():
        paths = ["/", "/about-the-data"] + [f"/prices/{info(i)[0]}" for i in items]
        today = date.today().isoformat()
        urls = "".join(f"<url><loc>{SITE_URL}{p}</loc><lastmod>{today}</lastmod></url>" for p in paths)
        xml = ('<?xml version="1.0" encoding="UTF-8"?>'
               f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>')
        return Response(xml, mimetype="application/xml")

    @server.route("/robots.txt")
    def site_robots():
        return Response(f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n", mimetype="text/plain")
