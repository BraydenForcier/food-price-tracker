"""
Step 2: Dash dashboard for U.S. average food prices (BLS).

Run:  pip install dash pandas plotly
      python app.py   ->  open http://127.0.0.1:8050  (home page)
                          and http://127.0.0.1:8050/tracker/  (interactive chart)

Reads data/prices.csv (created by fetch_prices.py).
Missing months (e.g. Oct 2025, no BLS data) show as real gaps in the charts.
"""
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import Dash, Input, Output, dash_table, dcc, html

from pages import register

DATA = Path(__file__).parent / "data" / "prices.csv"
MAX_FALLBACK_MONTHS = 2  # how far we may look for a "year ago" month


# ---------- data ----------
def load() -> pd.DataFrame:
    """Load prices and reindex every item to a full monthly range so that
    missing months become NaN (charts then show a gap, not a fake line)."""
    df = pd.read_csv(DATA, parse_dates=["date"])
    full = pd.date_range(df["date"].min(), df["date"].max(), freq="MS")
    frames = []
    for item, g in df.groupby("item"):
        s = g.set_index("date")["price"].reindex(full)
        frames.append(
            pd.DataFrame(
                {"date": full, "item": item, "unit": g["unit"].iloc[0],
                 "series_id": g["series_id"].iloc[0], "price": s.values}
            )
        )
    return pd.concat(frames, ignore_index=True)


def year_over_year(df: pd.DataFrame) -> pd.DataFrame:
    """Latest price vs. the same month a year earlier. If that month is
    missing, use the nearest available month within +/- 2 months and say so."""
    rows = []
    for item, g in df.groupby("item"):
        g = g.dropna(subset=["price"]).set_index("date")["price"]
        latest_date = g.index.max()
        target = latest_date - pd.DateOffset(years=1)
        cands = g[(g.index >= target - pd.DateOffset(months=MAX_FALLBACK_MONTHS))
                  & (g.index <= target + pd.DateOffset(months=MAX_FALLBACK_MONTHS))]
        unit = df.loc[df["item"] == item, "unit"].iloc[0]
        if cands.empty:
            rows.append({"Item": item, "Unit": unit,
                         "Latest": g.loc[latest_date], "Month": latest_date.strftime("%b %Y"),
                         "Year ago": np.nan, "Compared to": "n/a", "Change %": np.nan})
            continue
        nearest = min(cands.index, key=lambda d: abs((d - target).days))
        label = nearest.strftime("%b %Y")
        if nearest != target:
            label += " (nearest available)"
        rows.append({
            "Item": item, "Unit": unit,
            "Latest": round(g.loc[latest_date], 2), "Month": latest_date.strftime("%b %Y"),
            "Year ago": round(g.loc[nearest], 2), "Compared to": label,
            "Change %": round((g.loc[latest_date] / g.loc[nearest] - 1) * 100, 1),
        })
    out = pd.DataFrame(rows)
    return out.sort_values("Change %", ascending=False, key=lambda s: s.abs()).reset_index(drop=True)


DF = load()
MOVERS = year_over_year(DF)
ITEMS = sorted(DF["item"].unique())
LATEST = DF.dropna(subset=["price"])["date"].max().strftime("%B %Y")


# ---------- layout ----------
# The interactive dashboard lives at /tracker/. The crawlable pages (home page,
# item pages, about page, sitemap) are added to the same server by pages.py.
app = Dash(__name__, title="Food Price Tracker", url_base_pathname="/tracker/")
server = app.server  # for deployment (gunicorn app:server)
register(server, DF)

app.layout = html.Div(
    style={"maxWidth": "1000px", "margin": "0 auto", "padding": "24px",
           "fontFamily": "system-ui, sans-serif"},
    children=[
        html.Div([html.A("← All food prices", href="/"), html.Span("  |  "),
                  html.A("About the data", href="/about-the-data")]),
        html.H1("U.S. Food Price Tracker"),
        html.P(f"Average retail prices from the Bureau of Labor Statistics. "
               f"Latest data: {LATEST}."),
        html.H3("Biggest movers vs. a year ago"),
        dash_table.DataTable(
            data=MOVERS.to_dict("records"),
            columns=[{"name": c, "id": c} for c in MOVERS.columns],
            sort_action="native",
            style_cell={"textAlign": "left", "padding": "6px"},
            style_header={"fontWeight": "bold"},
            style_data_conditional=[
                {"if": {"filter_query": "{Change %} > 0", "column_id": "Change %"}, "color": "#b3261e"},
                {"if": {"filter_query": "{Change %} < 0", "column_id": "Change %"}, "color": "#1b7f3b"},
            ],
        ),
        html.H3("Price history", style={"marginTop": "32px"}),
        dcc.Dropdown(ITEMS, ["Eggs, grade A large"], multi=True, id="items"),
        dcc.RadioItems(
            id="mode",
            options=[{"label": " Actual price ($)", "value": "price"},
                     {"label": " Indexed (first month = 100), to compare items", "value": "index"}],
            value="price", inline=True, style={"margin": "12px 0"},
            inputStyle={"marginLeft": "12px"},
        ),
        dcc.Graph(id="chart"),
        html.P("Gaps in a line mean BLS has no data for that month (for example, "
               "October 2025, when data collection was disrupted by the federal "
               "government shutdown).", style={"fontSize": "0.85em", "color": "#555"}),
    ],
)


# ---------- callbacks ----------
def build_figure(items, mode) -> go.Figure:
    fig = go.Figure()
    for item in items or []:
        g = DF[DF["item"] == item]
        y = g["price"]
        if mode == "index":
            y = y / y.dropna().iloc[0] * 100
        unit = g["unit"].iloc[0]
        fig.add_trace(go.Scatter(
            x=g["date"], y=y, name=item, mode="lines", connectgaps=False,
            hovertemplate=("%{x|%b %Y}: " + ("%{y:.1f}" if mode == "index" else "$%{y:.2f} " + unit)
                           + "<extra>" + item + "</extra>"),
        ))
    fig.update_layout(
        yaxis_title="Index (start = 100)" if mode == "index" else "Price ($)",
        margin={"t": 20}, hovermode="x unified", template="plotly_white",
        legend={"orientation": "h", "y": -0.2},
    )
    return fig


@app.callback(Output("chart", "figure"), Input("items", "value"), Input("mode", "value"))
def update_chart(items, mode):
    return build_figure(items, mode)


if __name__ == "__main__":
    app.run(debug=True)
