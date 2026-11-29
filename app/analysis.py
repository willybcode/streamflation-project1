"""Window-scoped analysis shared by every chart and the CSV export.

The dashboard previously had a structural inconsistency: Q2/Q3a/Q5 followed
the selected analysis window, while Q1/Q3b/Q4a/Q4b silently kept showing their
full historical range. These helpers define one interpretation of a window so
no view can disagree with another:

* the baseline is each plan's price at the window start;
* the endpoint is each plan's price in the last selected month;
* an event belongs to the window if its effective date falls inside it;
* yearly Q4 bars include every calendar year touched by the window.

The market index remains equal-weight: it describes a basket of advertised
plans, not an average household bill. Q4b is a per-plan comparison, so it does
not have that denominator problem.
"""

from __future__ import annotations

from dataclasses import dataclass
import pandas as pd


EVENT_COLUMNS = [
    "service_name", "plan_id", "plan_label", "tier", "addon", "discontinued",
    "effective_date", "price_usd", "prev_price", "prev_date", "change_usd",
    "change_pct", "months_since_prev", "is_launch", "launch_date", "launch_price",
]


def _at_month(monthly: pd.DataFrame, month: pd.Timestamp) -> pd.DataFrame:
    """Last recorded observation on/before a month for each plan."""
    if monthly.empty:
        return monthly
    eligible = monthly[monthly["month"] <= month]
    if eligible.empty:
        return eligible
    return eligible.sort_values(["plan_id", "month"]).groupby("plan_id", sort=False).tail(1)


def _format_dates(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    out = df.copy()
    for col in columns:
        if col in out:
            out[col] = pd.to_datetime(out[col]).dt.strftime("%Y-%m-%d")
    return out


def export_events(data: dict[str, pd.DataFrame], services: list[str], tiers: list[str],
                  advanced: list[str], window: list[int], months: pd.DatetimeIndex) -> pd.DataFrame:
    """CSV-ready price events visible under the current filters and window."""
    start, end = months[window[0]], months[window[1]]
    events = data["events"]
    mask = events["service_name"].isin(services) & events["tier"].isin(tiers)
    mask &= events["effective_date"].between(start, end + pd.offsets.MonthEnd(0))
    if "y" not in (advanced or []):
        mask &= (~events["addon"]) & (~events["discontinued"])
    out = events.loc[mask, EVENT_COLUMNS].copy()
    return _format_dates(out, ["effective_date", "prev_date", "launch_date"])


def export_monthly(data: dict[str, pd.DataFrame], services: list[str], tiers: list[str],
                   advanced: list[str], window: list[int], months: pd.DatetimeIndex) -> pd.DataFrame:
    """CSV-ready monthly prices, including inflation-adjusted prices."""
    start, end = months[window[0]], months[window[1]]
    monthly = data["monthly"]
    mask = monthly["service_name"].isin(services) & monthly["tier"].isin(tiers)
    mask &= monthly["month"].between(start, end)
    if "y" not in (advanced or []):
        mask &= (~monthly["addon"]) & (~monthly["discontinued"])
    cols = ["month", "service_name", "plan_id", "plan_label", "tier", "price",
            "price_real", "cpi", "cpi_imputed", "addon", "discontinued"]
    return _format_dates(monthly.loc[mask, cols], ["month"])


def export_yoy(data: dict[str, pd.DataFrame], window: list[int],
               months: pd.DatetimeIndex) -> pd.DataFrame:
    """Year-over-year market comparison for calendar years touched by the window."""
    first_year, last_year = months[window[0]].year, months[window[1]].year
    return data["yoy"][data["yoy"]["year"].between(first_year, last_year)].copy()


def export_csv(data: dict[str, pd.DataFrame], services: list[str], tiers: list[str],
               advanced: list[str], window: list[int], months: pd.DatetimeIndex,
               dataset: str = "events") -> str:
    """Serialise the selected analytical view as CSV text."""
    if dataset == "monthly":
        df = export_monthly(data, services, tiers, advanced, window, months)
    elif dataset == "yoy":
        df = export_yoy(data, window, months)
    elif dataset == "ad_gap":
        df = export_ad_gap(data, services, window, months)
    elif dataset == "plan_growth":
        df = export_plan_growth(data, services, tiers, advanced, window, months)
    else:
        df = export_events(data, services, tiers, advanced, window, months)
    return df.to_csv(index=False, date_format="%Y-%m-%d", lineterminator="\n")


@dataclass(frozen=True)
class WindowAnalysis:
    events: pd.DataFrame
    monthly: pd.DataFrame
    summary: pd.DataFrame
    gap: pd.DataFrame
    yoy: pd.DataFrame
    start: pd.Timestamp
    end: pd.Timestamp
    cpi_start: float
    cpi_end: float
    market_start: float
    market_end: float


def analyse(data: dict[str, pd.DataFrame], services: list[str], tiers: list[str],
            advanced: list[str], window: list[int], months: pd.DatetimeIndex) -> WindowAnalysis:
    """Return all data the nine charts need for one consistent window."""
    services, tiers = services or [], tiers or []
    start, end = months[window[0]], months[window[1]]
    keep_advanced = "y" in (advanced or [])

    monthly_all = data["monthly"]
    mask = monthly_all["service_name"].isin(services) & monthly_all["tier"].isin(tiers)
    if not keep_advanced:
        mask &= (~monthly_all["addon"]) & (~monthly_all["discontinued"])
    monthly_available = monthly_all.loc[mask].copy()
    monthly = monthly_available[monthly_available["month"].between(start, end)].copy()

    base = _at_month(monthly_available, start).set_index("plan_id")
    end_state = _at_month(monthly_available, end).set_index("plan_id")

    # Start from every plan observed by the window end. Plans that launched
    # later get their first in-window observation as baseline and are flagged
    # partial_window, rather than being silently dropped by an inner join.
    baseline = base[["month", "price"]].rename(columns={"month": "start_date", "price": "start_price"})
    summary = end_state[["service_name", "plan_label", "tier", "addon", "discontinued",
                         "month", "price"]].rename(columns={"month": "end_date", "price": "end_price"})
    summary = summary.join(baseline, how="left")

    first_state = (monthly_available.sort_values(["plan_id", "month"])
                   .groupby("plan_id", sort=False).head(1).set_index("plan_id"))
    first_in_window = first_state[(first_state["month"] >= start) & (first_state["month"] <= end)]
    summary.loc[first_in_window.index, "start_date"] = first_in_window["month"]
    summary.loc[first_in_window.index, "start_price"] = first_in_window["price"]

    summary = summary.dropna(subset=["start_date", "start_price", "end_date", "end_price"])
    summary["change_usd"] = (summary["end_price"] - summary["start_price"]).round(2)
    summary["change_pct"] = ((summary["end_price"] / summary["start_price"] - 1) * 100).round(1)
    summary["months_tracked"] = ((summary["end_date"] - summary["start_date"]).dt.days / 30.44).round(1)
    summary["cagr_pct"] = np_safe_cagr(summary["end_price"], summary["start_price"], summary["months_tracked"])
    summary["partial_window"] = summary["start_date"] > start
    # Inflation must cover exactly the same interval as each plan's growth,
    # including plans whose baseline is their first observation inside the window.
    cpi_by_month = data["market"].set_index("month")["cpi_index"]
    summary["cpi0"] = summary["start_date"].map(cpi_by_month)
    summary["cpi1"] = summary["end_date"].map(cpi_by_month)
    summary = summary.reset_index()

    events = data["events"]
    mask = events["service_name"].isin(services) & events["tier"].isin(tiers)
    mask &= events["effective_date"].between(start, end + pd.offsets.MonthEnd(0))
    if not keep_advanced:
        mask &= (~events["addon"]) & (~events["discontinued"])
    events = events.loc[mask].copy()

    gap = data["gap"]
    mask = gap["service_name"].isin(services) & gap["month"].between(start, end)
    gap = gap.loc[mask].copy()

    first_year, last_year = start.year, end.year
    yoy = data["yoy"][data["yoy"]["year"].between(first_year, last_year)].copy()

    market = data["market"].set_index("month")
    cpi_start = float(market.loc[start, "cpi_index"])
    cpi_end = float(market.loc[end, "cpi_index"])
    market_start = float(market.loc[start, "market_index"])
    market_end = float(market.loc[end, "market_index"])

    return WindowAnalysis(events, monthly, summary, gap, yoy, start, end,
                          cpi_start, cpi_end, market_start, market_end)


def np_safe_cagr(end: pd.Series, start: pd.Series, months: pd.Series) -> pd.Series:
    return (((end / start) ** (12 / months.clip(lower=1))) - 1) * 100


def market_kpis(view: WindowAnalysis) -> tuple[str, str]:
    """Market-index and CPI growth over exactly the selected window."""
    index_change = (view.market_end / view.market_start - 1) * 100
    cpi_change = (view.cpi_end / view.cpi_start - 1) * 100
    return f"{index_change:+.1f}%", f"{cpi_change:+.1f}%"


def export_ad_gap(data: dict[str, pd.DataFrame], services: list[str],
                  window: list[int], months: pd.DatetimeIndex) -> pd.DataFrame:
    """CSV-ready ad-supported versus ad-free premium."""
    start, end = months[window[0]], months[window[1]]
    gap = data["gap"]
    mask = gap["service_name"].isin(services) & gap["month"].between(start, end)
    cols = ["month", "service_name", "with ads", "no ads", "gap_usd", "gap_pct"]
    return _format_dates(gap.loc[mask, cols], ["month"])


def export_plan_growth(data: dict[str, pd.DataFrame], services: list[str], tiers: list[str],
                       advanced: list[str], window: list[int], months: pd.DatetimeIndex) -> pd.DataFrame:
    """Window-scoped plan growth used by Q1 and Q4b."""
    view = analyse(data, services, tiers, advanced, window, months)
    return _format_dates(view.summary, ["start_date", "end_date"])
