"""Streamflation — interactive dashboard (Plotly + Dash).

Run with:  python app/app.py   then open http://127.0.0.1:8050

Layout: one analysis window + tier/service filters drive every view (linked
views), a Q1–Q5 chart grid, and a "my subscriptions" cost calculator.
"""

from __future__ import annotations

import dash
from dash import Input, Output, State, callback, dcc, html, no_update
import pandas as pd

from analysis import analyse, export_csv, market_kpis
from figures import (TIER_COLORS, apply_theme, empty_fig, fig_calculator, fig_dumbbell,
                     fig_gap_dumbbell, fig_gap_lines, fig_growth_vs_inflation, fig_heatmap,
                     fig_hike_scatter, fig_timeline, fig_yoy_inflation, load_data)

DATA = load_data()
MONTHS = pd.date_range("2010-06-01", "2026-09-01", freq="MS")
ALL_SERVICES = sorted(DATA["events"]["service_name"].unique())
ALL_TIERS = ["no ads", "with ads", "add-on"]

app = dash.Dash(__name__, title="Streamflation — streaming price tracker 2010–2026")
server = app.server

GRAPH_CONFIG = {"displaylogo": False, "scrollZoom": True, "modeBarButtonsToRemove": ["lasso2d", "select2d"]}


def card(title: str, chart_type: str, question: str, graph_id: str, details: str | None = None,
         span: int = 1) -> html.Div:
    """One analysis card: visible question line, optional collapsible 'how to read' text."""
    children = [
        html.Div(className="card-head", children=[
            html.H3(title),
            html.Span(chart_type, className="badge"),
        ]),
        html.P(question, className="q"),
    ]
    if details:
        children.append(html.Details(className="more", children=[
            html.Summary("How to read this chart"),
            html.P(details, className="details-body"),
        ], open=False))
    children.append(dcc.Graph(id=graph_id, config=GRAPH_CONFIG))
    return html.Div(className=f"card span{span}", children=children)


app.layout = html.Div(className="page", children=[
    dcc.Store(id="theme-store", data="light", storage_type="local"),
    dcc.Store(id="theme-class", data="light"),
    # ---------------- header ----------------
    html.Div(className="header", children=[
        html.Div([
            html.H1("Streamflation"),
            html.P("An interactive analysis of US streaming price increases, 2010–2026. "
                   "Prices are standard monthly list prices; inflation is US CPI-U.",
                   className="subtitle"),
        ]),
        html.Div(className="kpis", children=[
            html.Div([html.Div(id="kpi1", className="kpi-v", children="–"),
                      html.Div("price increases in window", className="kpi-l")]),
            html.Div([html.Div(id="kpi2", className="kpi-v", children="–"),
                      html.Div("median hike size", className="kpi-l")]),
            html.Div([html.Div(id="kpi3", className="kpi-v", children="–"),
                      html.Div("equal-weight market index", className="kpi-l")]),
            html.Div([html.Div(id="kpi4", className="kpi-v", children="–"),
                      html.Div("US inflation, same window", className="kpi-l")]),
        ]),
        html.Button(id="theme-toggle", className="theme-toggle", n_clicks=0,
                    children=[html.Span(className="dot"),
                              html.Span("Dark mode", id="theme-toggle-label")]),
    ]),

    html.Div(className="guided", children=[
        html.Div([
            html.Strong("Start with a guided exploration"),
            html.Span(" or set your own filters below"),
        ], className="guided-title"),
        html.Div(className="quick", children=[
            html.Button("2022–2025 clustering wave", id="guided-cluster", n_clicks=0,
                        className="guided-btn"),
            html.Button("Compare ad-free premiums", id="guided-adfree", n_clicks=0,
                        className="guided-btn"),
            html.Button("Test inflation since 2015", id="guided-inflation", n_clicks=0,
                        className="guided-btn"),
        ]),
    ]),

    html.Div(className="export", children=[
        html.Div(children=[
            html.Strong("Export this view"),
            html.Span(" — the CSV follows the same service, tier and window filters",
                      className="muted"),
        ]),
        dcc.Dropdown(id="export-dataset", value="events", clearable=False,
                     options=[{"label": "Price changes", "value": "events"},
                              {"label": "Monthly prices (with real prices)", "value": "monthly"},
                              {"label": "Plan growth in selected window", "value": "plan_growth"},
                              {"label": "Ad-free premium history", "value": "ad_gap"},
                              {"label": "Yearly streaming vs inflation", "value": "yoy"}],
                     style={"minWidth": "250px"}),
        html.Button("Download CSV", id="download-csv", n_clicks=0,
                    className="btn"),
        dcc.Download(id="download-data"),
    ]),

    html.Div(className="findings", children=[
        html.Div(className="findings-head", children=[
            html.Strong("Findings for the current selection"),
            html.Span("These sentences update with the filters", className="muted"),
        ]),
        html.Ul([
            html.Li(id="finding-events"),
            html.Li(id="finding-growth"),
            html.Li(id="finding-cluster"),
            html.Li(id="finding-inflation"),
        ]),
    ]),

    html.Div(className="layout", children=[
        # ---------------- control rail ----------------
        html.Div(className="rail", children=[
            # ---- services -------------------------------------------------
            html.Div(className="field", children=[
                html.Div(className="field-head", children=[
                    html.Label("Services", htmlFor="services"),
                    html.Span(id="services-count", className="field-count"),
                ]),
                # A direct checklist, not a dropdown: there are only 8 services,
                # so a popup just hid options behind a scroll and a click.
                dcc.Checklist(
                    id="services",
                    options=[{"label": s, "value": s} for s in ALL_SERVICES],
                    value=ALL_SERVICES,
                    className="service-checks",
                ),
                html.Div(className="quick", children=[
                    html.Button("All", id="svc-all", n_clicks=0, className="chip-btn"),
                    html.Button("None", id="svc-none", n_clicks=0, className="chip-btn"),
                ]),
            ]),

            # ---- tier -----------------------------------------------------
            html.Div(className="field", children=[
                html.Label("Plan tier"),
                dcc.Checklist(
                    id="tiers",
                    options=[{"label": t, "value": t} for t in ALL_TIERS],
                    value=ALL_TIERS, className="tier-chips"),
                html.Div("Colours match the charts", className="field-hint"),
            ]),

            # ---- window ---------------------------------------------------
            html.Div(className="field", children=[
                html.Div(className="field-head", children=[
                    html.Label("Analysis window"),
                    html.Span(id="window-label", className="field-count"),
                ]),
                dcc.RangeSlider(
                    id="window", min=0, max=len(MONTHS) - 1, step=1,
                    value=[0, len(MONTHS) - 1],
                    marks={i: str(y) for i, y in enumerate(MONTHS.year)
                           if y % 5 == 0 and (i == 0 or y != MONTHS.year[i - 1])},
                    tooltip={"placement": "bottom", "always_visible": False},
                    className="window-slider"),
                html.Div(className="quick", children=[
                    html.Button("2010–2026", id="win-all", n_clicks=0, className="chip-btn"),
                    html.Button("Since 2020", id="win-2020", n_clicks=0, className="chip-btn"),
                    html.Button("Since 2022", id="win-2022", n_clicks=0, className="chip-btn"),
                ]),
            ]),

            # ---- options --------------------------------------------------
            html.Div(className="field", children=[
                dcc.Checklist(
                    id="advanced",
                    options=[{"label": "Include discontinued & add-on plans",
                              "value": "y"}],
                    value=["y"], className="switch-row"),
            ]),

            html.Button("Reset all filters", id="reset", n_clicks=0, className="btn btn-wide"),

            html.Div(className="rail-help", children=[
                html.Details(children=[
                    html.Summary("How to use this dashboard"),
                    html.Ul([
                        html.Li("Q1–Q5 answer the five analysis questions, marked on each card."),
                        html.Li("Hover any mark for exact values; scroll to zoom."),
                        html.Li("Click a row in Q1 or a dot in Q2 to isolate that service."),
                        html.Li("Move the window to re-test any period."),
                    ]),
                ], open=False),
            ]),
        ]),

        # ---------------- question grid ----------------
        html.Div(className="grid", children=[
            # Q1 is full width: 20 plan rows on a categorical axis need the room,
            # and a half-width card would stretch its neighbour to a useless height.
            card("Q1 · Price rise since launch", "Dumbbell chart",
                 "How much has each plan's price risen since launch, and who leads?",
                 "fig-q1",
                 details=("Each row is one plan. The grey dot is its launch price, the blue dot "
                          "its latest price, and the connecting line is the increase. Rows are "
                          "sorted by percent growth, so the biggest riser is at the top. Hover for "
                          "exact dates plus the dollar and percent change; click a row to isolate "
                          "that service everywhere."),
                 span=2),
            card("Q2 · Do hikes cluster in time?", "Event dot plot (timeline)",
                 "Do competitors raise prices together, or independently?",
                 "fig-q2a",
                 details=("Each dot is one price change at its exact effective date, on the row of "
                          "the service that made it. Dot size is the size of the hike. Clustering "
                          "shows up as dots stacking vertically on the same date: four months "
                          "contain four or more simultaneous changes. Click a dot to isolate that "
                          "service.")),
            card("Q2 · Increases per service per year", "Heatmap",
                 "The same question as counts: which service hikes often, and in which years "
                 "did the whole market move?",
                 "fig-q2b",
                 details=("Rows are services, columns are years, and each cell counts price "
                          "increases, shaded from pale to dark. Dark horizontal bands mark a service "
                          "that raises prices often; dark vertical bands mark a year when most of "
                          "the market moved at once.")),
            card("Q3 · The price of going ad-free, service by service", "Small multiples",
                 "How much extra does it cost to remove ads, and is that premium growing?",
                 "fig-q3a",
                 details=("One panel per service, so the seven lines never overlap. Each panel plots "
                          "the cheapest no-ads plan minus the cheapest with-ads plan, every month, "
                          "with the latest value labelled in the corner. Panels share the same "
                          "vertical scale, so heights are directly comparable: a taller panel means a "
                          "bigger ad-free premium. Steps, not curves, because a price only changes on "
                          "a specific date. Six of seven services end higher than they started."),
                 span=2),
            card("Q3 · Today's ad-free premium", "Dumbbell chart",
                 "What does the ad-free upgrade cost right now, service by service?",
                 "fig-q3b",
                 details=("One row per service at the end of the selected window: the amber dot is "
                          "the cheapest with-ads plan, the blue dot the cheapest no-ads plan, and the "
                          "line between them is the premium, sorted largest at the top. This is the "
                          "ad-free premium chart above collapsed to its latest value, but shown in "
                          "absolute dollars so you can see what the upgrade actually costs."),
                 span=2),
            card("Q4 · Faster than inflation, year by year?", "Paired bar chart",
                 "In which years did streaming prices outpace the general cost of living?",
                 "fig-q4a",
                 details=("Each year compares two things side by side: how much streaming prices rose "
                          "that year, and how much US inflation rose that year. Because every year is "
                          "self-contained, one early price cut cannot distort later years the way it "
                          "does in a cumulative index. Red above grey means streaming outpaced "
                          "inflation; grey above red means it lagged, as in 2021 when inflation spiked. "
                          "The multiple above each pair says how many times inflation the streaming "
                          "increase was. This is the market benchmark across all tracked plans, "
                          "independent of the service filter. It weights every advertised plan equally "
                          "because subscriber counts are unavailable; it is a plan basket, not the "
                          "average household bill."),
                 span=2),
            card("Q4 · Every plan vs inflation", "Scatter plot with reference line",
                 "Which individual plans beat inflation over the selected window?",
                 "fig-q4b",
                 details=("Each bubble is one plan, so there is no market weighting. Horizontal "
                          "position is US inflation over the selected window; vertical position is "
                          "that plan's price growth over exactly the same window; bubble size is "
                          "months observed. Above the dotted line the plan outran inflation; below "
                          "it the plan lost ground in real terms. This is the counterpart to Q4a: "
                          "Q4a describes an equally weighted market basket, while Q4b shows each "
                          "plan separately.")),
            card("Q5 · Small steps or big jumps?", "Bubble scatter plot",
                 "How do services raise prices: often and a little, or rarely and a lot?",
                 "fig-q5",
                 details=("Each bubble is a single price change. Horizontal position is months since "
                          "that plan's previous change, vertical position is the hike in percent, and "
                          "bubble size is the change in dollars. Frequent small increases crowd the "
                          "bottom left; rare large jumps sit high and right.")),
        ]),
    ]),

    # ---------------- calculator ----------------
    html.Div(className="card calc", children=[
        html.H3("My subscriptions — monthly cost calculator"),
        html.P("Tick the services you would subscribe to and see what the bundle costs over time. "
               "The step area is the total monthly cost; bars break the latest month down by service.",
               className="q"),
        html.Div(className="calc-controls", children=[
            dcc.Checklist(id="calc-services",
                          options=[{"label": s, "value": s} for s in ALL_SERVICES],
                          value=ALL_SERVICES[:4], inline=True,
                          className="calc-checks"),
            dcc.RadioItems(id="calc-mode",
                           options=["Cheapest ad-free", "Cheapest with ads", "Cheapest plan overall"],
                           value="Cheapest ad-free", inline=True,
                           className="calc-radios"),
        ]),
        html.Div(id="calc-kpis", className="kpis", children=[
            html.Div([html.Div(id="ckpi1", className="kpi-v", children="–"),
                      html.Div("monthly cost at window end", className="kpi-l")]),
            html.Div([html.Div(id="ckpi2", className="kpi-v", children="–"),
                      html.Div("change across window", className="kpi-l")]),
            html.Div([html.Div(id="ckpi3", className="kpi-v", children="–"),
                      html.Div("biggest single jump", className="kpi-l")]),
        ]),
        dcc.Graph(id="fig-calc", config=GRAPH_CONFIG),
    ]),

    # ---------------- footer ----------------
    html.Footer(children=[
        html.P("Price data: Streaming Price Tracker (streamingpricetracker.com), CC BY 4.0. "
               "Inflation data: U.S. Bureau of Labor Statistics (CPIAUCSL) via FRED. "
               "Cross-check dataset: “Streaming Service Price History” by Takumi Watanabe (Kaggle, CC0). "
               "Service brand colours from Streaming Price Tracker. "
               "Built with Plotly + Dash (PyViz)."),
    ]),
])


# ---------------------------------------------------------------------------
# Shared filtering
# ---------------------------------------------------------------------------
@callback(
    Output("kpi1", "children"), Output("kpi2", "children"),
    Output("kpi3", "children"), Output("kpi4", "children"),
    Output("window-label", "children"),
    Output("finding-events", "children"), Output("finding-growth", "children"),
    Output("finding-cluster", "children"), Output("finding-inflation", "children"),
    Output("fig-q1", "figure"), Output("fig-q2a", "figure"), Output("fig-q2b", "figure"),
    Output("fig-q5", "figure"), Output("fig-q3a", "figure"), Output("fig-q3b", "figure"),
    Output("fig-q4a", "figure"), Output("fig-q4b", "figure"),
    Input("services", "value"), Input("tiers", "value"),
    Input("window", "value"), Input("advanced", "value"),
    Input("theme-store", "data"),
)
def update_all(services, tiers, window, advanced, theme):
    dark = theme == "dark"
    services = services or []
    tiers = tiers or []
    view = analyse(DATA, services, tiers, advanced, window, MONTHS)
    hikes = view.events[(~view.events["is_launch"]) & (view.events["change_usd"] > 0)]
    # The findings panel excludes add-ons (a $2.99 Prime add-on is not a plan
    # price), so the headline KPI must use the same population or the two
    # numbers disagree on screen.
    hikes_only = hikes[~hikes["addon"]]

    kpi1 = f"{len(hikes_only)}" if len(hikes_only) else "0"
    kpi2 = f"+{hikes_only['change_pct'].median():.1f}%" if len(hikes_only) else "–"
    kpi3, kpi4 = market_kpis(view)
    if hikes_only.empty:
        finding_events = "No price increases in the selected services, tiers and window."
    else:
        top = hikes_only.sort_values("change_pct", ascending=False).iloc[0]
        finding_events = (f"{len(hikes_only)} price increases are visible. The largest is "
                          f"{top['plan_id']} on {top['effective_date']:%d %b %Y}: "
                          f"${top['prev_price']:.2f} to ${top['price_usd']:.2f} "
                          f"({top['change_pct']:+.1f}%).")
    if view.summary.empty:
        finding_growth = "No plans have both a start and an endpoint in this selection."
    else:
        top_growth = view.summary.sort_values("change_pct", ascending=False).iloc[0]
        partial = " (partial window: the plan starts after the window opens)" if top_growth["partial_window"] else ""
        finding_growth = (f"Strongest window growth: {top_growth['plan_id']} "
                          f"${top_growth['start_price']:.2f} to ${top_growth['end_price']:.2f} "
                          f"({top_growth['change_pct']:+.1f}%){partial}.")
    if hikes_only.empty:
        finding_cluster = "No increases to analyse for clustering."
    else:
        monthly_counts = hikes_only.groupby(hikes_only["effective_date"].dt.to_period("M")).size()
        peak = monthly_counts.idxmax().to_timestamp()
        count = int(monthly_counts.max())
        finding_cluster = (f"Peak clustering: {count} increases in {peak:%B %Y}."
                           if count > 1 else "No month contains more than one increase.")
    market_change = float(kpi3.strip("%"))
    cpi_change = float(kpi4.strip("%"))
    if abs(market_change - cpi_change) < 0.05:
        finding_inflation = "The equal-weight market basket rose at the same rate as inflation over the selected window."
    else:
        verdict = "ahead of" if market_change > cpi_change else "behind"
        finding_inflation = (f"The equal-weight market basket is {abs(market_change - cpi_change):.1f} "
                             f"percentage points {verdict} inflation over the selected window.")

    figs = [
        fig_dumbbell(view.summary, view.start, view.end),
        fig_timeline(view.events, DATA["service_colors"], dark=dark),
        fig_heatmap(view.events, dark=dark),
        fig_hike_scatter(view.events, dark=dark),
        fig_gap_lines(view.gap, DATA["service_colors"], cols=4, dark=dark)
        if {"no ads", "with ads"}.issubset(tiers) else
        empty_fig("Select both no-ads and with-ads tiers to compare the premium"),
        fig_gap_dumbbell(view.gap, dark=dark)
        if {"no ads", "with ads"}.issubset(tiers) else
        empty_fig("Select both no-ads and with-ads tiers to compare the premium"),
        fig_yoy_inflation(view.yoy, dark=dark) if tiers and not view.monthly.empty else
        empty_fig("Select at least one matching plan tier"),
        fig_growth_vs_inflation(view.summary, view.monthly, dark=dark),
    ]
    return (kpi1, kpi2, kpi3, kpi4,
            f"{view.start:%b %Y} – {view.end:%b %Y}",
            finding_events, finding_growth, finding_cluster, finding_inflation,
            *[apply_theme(f, dark) for f in figs])


# ---------------------------------------------------------------------------
# Linked views: clicking a chart point isolates its service
# ---------------------------------------------------------------------------
@callback(
    Output("services", "value"),
    Input("fig-q1", "clickData"), Input("fig-q2a", "clickData"),
    prevent_initial_call=True,
)
def isolate_service(q1_click, q2_click):
    ctx = dash.callback_context
    if not ctx.triggered:
        return no_update
    point = ctx.triggered[0]["value"]
    if not point or "points" not in point or not point["points"]:
        return no_update
    p = point["points"][0]
    # Q2 timeline uses service names on the y axis; Q1 uses "Service | Plan" ids.
    label = p.get("y") or p.get("label") or ""
    service = label.split(" | ")[0]
    return [service]


# ---------------------------------------------------------------------------
# Calculator
# ---------------------------------------------------------------------------
@callback(
    Output("ckpi1", "children"), Output("ckpi2", "children"), Output("ckpi3", "children"),
    Output("fig-calc", "figure"),
    Input("calc-services", "value"), Input("calc-mode", "value"), Input("window", "value"),
    Input("theme-store", "data"),
)
def update_calc(services, mode, window, theme):
    dark = theme == "dark"
    services = services or []
    w0, w1 = MONTHS[window[0]], MONTHS[window[1]]
    monthly = DATA["monthly"]
    monthly = monthly[(monthly["month"] >= w0) & (monthly["month"] <= w1)]
    if not services:
        return "–", "–", "–", apply_theme(empty_fig("Tick at least one service"), dark)
    fig = apply_theme(fig_calculator(monthly, services, mode, DATA["service_colors"], dark=dark), dark)

    # KPI numbers recomputed with the same rules as fig_calculator
    mode_map = {"Cheapest ad-free": "no ads", "Cheapest with ads": "with ads"}
    pool = monthly[(~monthly["addon"]) & (~monthly["discontinued"])]
    pool = pool[pool["service_name"].isin(services)]
    if mode in mode_map:
        pool = pool[pool["tier"] == mode_map[mode]]
    if pool.empty:
        return "–", "–", "–", fig
    total = pool.groupby(["month", "service_name"])["price"].min().groupby("month").sum()
    last, first = float(total.iloc[-1]), float(total.iloc[0])
    jumps = total.diff().dropna()
    biggest = jumps.idxmax() if not jumps.empty and jumps.max() > 0 else None
    k3 = f"+${jumps.max():.2f} ({biggest:%b %Y})" if biggest is not None else "no jumps in window"
    delta = last - first
    return f"${last:.2f}", f"{'+' if delta >= 0 else '−'}${abs(delta):.2f}", k3, fig


# ---------------------------------------------------------------------------
# Guided explorations — meaningful questions, not arbitrary filter presets
# ---------------------------------------------------------------------------
@callback(
    Output("services", "value", allow_duplicate=True),
    Output("tiers", "value"),
    Output("window", "value"),
    Output("advanced", "value"),
    Input("guided-cluster", "n_clicks"),
    Input("guided-adfree", "n_clicks"),
    Input("guided-inflation", "n_clicks"),
    prevent_initial_call=True,
)
def guided_exploration(cluster, adfree, inflation):
    ctx = dash.callback_context
    last = len(MONTHS) - 1
    if ctx.triggered_id == "guided-cluster":
        return ALL_SERVICES, ["no ads", "with ads"], [_month_index(2022, 10), last], ["y"]
    if ctx.triggered_id == "guided-adfree":
        return ALL_SERVICES, ["no ads", "with ads"], [_month_index(2020), last], ["y"]
    return ALL_SERVICES, ALL_TIERS, [_month_index(2015), last], ["y"]


# ---------------------------------------------------------------------------
# CSV export — exactly the same window/filter logic as the charts
# ---------------------------------------------------------------------------
@callback(
    Output("download-data", "data"),
    Input("download-csv", "n_clicks"),
    State("services", "value"), State("tiers", "value"),
    State("advanced", "value"), State("window", "value"),
    State("export-dataset", "value"),
    prevent_initial_call=True,
)
def download_csv(n_clicks, services, tiers, advanced, window, dataset):
    text = export_csv(DATA, services, tiers, advanced, window, MONTHS, dataset)
    start, end = MONTHS[window[0]], MONTHS[window[1]]
    return dcc.send_string(text, f"streamflation_{dataset}_{start:%Y%m}_{end:%Y%m}.csv",
                           type="text/csv")


# ---------------------------------------------------------------------------
# Control rail: quick actions + live counters
# ---------------------------------------------------------------------------
def _month_index(year: int, month: int = 1) -> int:
    """Index of the first month on/after year-month, clamped to the data range."""
    after = MONTHS[MONTHS >= pd.Timestamp(year=year, month=month, day=1)]
    if len(after) == 0:
        return len(MONTHS) - 1
    return int(MONTHS.get_loc(after[0]))


@callback(
    Output("services", "value", allow_duplicate=True),
    Input("svc-all", "n_clicks"), Input("svc-none", "n_clicks"),
    prevent_initial_call=True,
)
def quick_services(all_clicks, none_clicks):
    ctx = dash.callback_context
    if not ctx.triggered:
        return no_update
    return ALL_SERVICES if ctx.triggered_id == "svc-all" else []


@callback(
    Output("window", "value", allow_duplicate=True),
    Input("win-all", "n_clicks"), Input("win-2020", "n_clicks"), Input("win-2022", "n_clicks"),
    prevent_initial_call=True,
)
def quick_window(all_clicks, y2020, y2022):
    ctx = dash.callback_context
    if not ctx.triggered:
        return no_update
    last = len(MONTHS) - 1
    return {
        "win-all": [0, last],
        "win-2020": [_month_index(2020), last],
        "win-2022": [_month_index(2022), last],
    }[ctx.triggered_id]


@callback(Output("services-count", "children"), Input("services", "value"))
def services_count(values):
    n = len(values or [])
    return f"{n}/{len(ALL_SERVICES)}"


# ---------------------------------------------------------------------------
# Theme toggle — flips the store, swaps the body class and relabels the button
# ---------------------------------------------------------------------------
app.clientside_callback(
    """
    function(n_clicks, current) {
        if (!n_clicks) { return [window.dash_clientside.no_update,
                                 window.dash_clientside.no_update,
                                 window.dash_clientside.no_update]; }
        const next = (current === "dark") ? "light" : "dark";
        document.body.classList.toggle("dark", next === "dark");
        return [next, next, next === "dark" ? "Light mode" : "Dark mode"];
    }
    """,
    Output("theme-store", "data", allow_duplicate=True),
    Output("theme-class", "data", allow_duplicate=True),
    Output("theme-toggle-label", "children"),
    Input("theme-toggle", "n_clicks"),
    State("theme-store", "data"),
    prevent_initial_call=True,
)


# ---------------------------------------------------------------------------
# Apply the saved theme on first load (the toggle sets the class on click, but a
# page reload starts with a bare <body>, so the store value has to be re-applied)
# ---------------------------------------------------------------------------
app.clientside_callback(
    """
    function(theme) {
        if (!theme) { return window.dash_clientside.no_update; }
        document.body.classList.toggle("dark", theme === "dark");
        return theme === "dark" ? "Light mode" : "Dark mode";
    }
    """,
    Output("theme-toggle-label", "children", allow_duplicate=True),
    Input("theme-store", "data"),
    prevent_initial_call="initial_duplicate",
)


# ---------------------------------------------------------------------------
# Reset
# ---------------------------------------------------------------------------
@callback(
    Output("services", "value", allow_duplicate=True),
    Output("tiers", "value"),
    Output("window", "value"),
    Output("advanced", "value"),
    Input("reset", "n_clicks"),
    prevent_initial_call=True,
)
def reset_filters(_):
    return ALL_SERVICES, ALL_TIERS, [0, len(MONTHS) - 1], ["y"]


if __name__ == "__main__":
    app.run(debug=False, host="127.0.0.1", port=8050)
