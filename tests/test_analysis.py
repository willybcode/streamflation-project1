"""Focused tests for the window-scoped analysis and CSV export.

Run: pytest -q
"""

from __future__ import annotations

import io
from pathlib import Path
import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import app as dashboard  # noqa: E402
from analysis import analyse, export_csv  # noqa: E402


SERVICES = dashboard.ALL_SERVICES
TIERS = dashboard.ALL_TIERS
MONTHS = dashboard.MONTHS
DATA = dashboard.DATA


def view(start: int, end: int, services=None, tiers=None):
    return analyse(DATA, services or SERVICES, tiers or TIERS, ["y"], [start, end], MONTHS)


def test_every_chart_data_changes_when_window_changes():
    """Regression: Q1/Q3b/Q4a/Q4b used to ignore the selected window."""
    full = view(0, len(MONTHS) - 1)
    recent = view(dashboard._month_index(2022), len(MONTHS) - 1)
    earlier_end = view(0, dashboard._month_index(2021, 12))

    assert not full.summary.equals(recent.summary), "Q1/Q4b must use window growth"
    assert not full.summary.equals(earlier_end.summary), "Q1/Q4b must use the window endpoint"
    assert not full.gap.equals(earlier_end.gap), "Q3a must follow the window"
    assert not full.yoy.equals(recent.yoy), "Q4a must filter calendar years"
    assert not full.events.equals(recent.events), "Q2/Q5 must filter events"
    assert not full.monthly.equals(recent.monthly), "monthly export must filter months"
    assert len(recent.yoy) < len(full.yoy)


def test_window_baseline_is_price_at_start_not_plan_launch():
    """Changing the start month must change a plan's measured price growth."""
    early = view(0, len(MONTHS) - 1).summary.set_index("plan_id")
    recent = view(dashboard._month_index(2022), len(MONTHS) - 1).summary.set_index("plan_id")

    plan = "Hulu | No Ads"
    assert early.loc[plan, "start_date"] < recent.loc[plan, "start_date"]
    assert early.loc[plan, "start_price"] == 11.99
    assert recent.loc[plan, "start_price"] == 12.99
    assert early.loc[plan, "end_price"] == recent.loc[plan, "end_price"] == 21.49
    assert early.loc[plan, "change_pct"] > recent.loc[plan, "change_pct"]

    # A plan first observed inside the window uses that observation as its
    # baseline and is explicitly flagged as partial-window growth.
    assert recent.loc["Netflix | Standard with Ads", "partial_window"]
    assert recent.loc["Netflix | Standard with Ads", "start_price"] == 6.99
    assert recent.loc["Netflix | Standard with Ads", "start_date"] == pd.Timestamp("2022-11-01")


def test_every_chart_follows_window_in_callback_figures():
    """The rendered figures, not only the analysis tables, must be window-scoped."""
    full = dashboard.update_all(SERVICES, TIERS, [0, 195], ["y"], "light")
    recent = dashboard.update_all(SERVICES, TIERS, [139, 195], ["y"], "light")
    early_end = dashboard.update_all(SERVICES, TIERS, [0, 139], ["y"], "light")

    # Q1, Q2a, Q2b, Q5, Q3a, Q4a, Q4b change when the start changes.
    for idx in (0, 1, 2, 3, 4, 6, 7):
        assert full[9 + idx].to_json() != recent[9 + idx].to_json()
    # Q3b uses the endpoint month, so it changes when the endpoint changes.
    assert full[9 + 5].to_json() != early_end[9 + 5].to_json()
    # Since 2022 ends in the same month, Q3b is legitimately identical.
    assert full[9 + 5].to_json() == recent[9 + 5].to_json()


def test_partial_window_plan_uses_matching_inflation_period():
    recent = view(dashboard._month_index(2022), len(MONTHS) - 1).summary.set_index("plan_id")
    row = recent.loc["Netflix | Standard with Ads"]
    assert row["partial_window"]
    assert row["cpi0"] < row["cpi1"]
    assert row["start_date"].year == 2022
    assert row["end_date"].year == 2026


def test_q1_plots_two_distinct_dots_per_plan():
    """Regression: renaming the legend labels made both traces plot the end
    price, so the start dot sat exactly underneath the end dot and vanished."""
    fig = dashboard.update_all(SERVICES, TIERS, [0, 195], ["y"], "light")[9]
    starts = [t for t in fig.data if t.name == "Window start"]
    ends = [t for t in fig.data if t.name == "Window end"]
    assert len(starts) == 1 and len(ends) == 1

    start_x = list(starts[0].x)
    end_x = list(ends[0].x)
    assert len(start_x) == len(end_x) == 20
    # Nearly every plan changed price over 16 years, so the two arrays must differ.
    changed = sum(a != b for a, b in zip(start_x, end_x))
    assert changed >= 15, f"only {changed} plans show a start-to-end difference"
    # And the start prices must be the window-start prices, not the latest ones.
    assert min(start_x) <= min(end_x)


def test_findings_are_derived_from_current_filters():
    out = dashboard.update_all(SERVICES, TIERS, [0, 195], ["y"], "light")
    assert out[5].startswith("66 price increases")
    assert "42.9%" in out[5]
    # The headline KPI and the findings sentence must describe the same
    # population (add-ons excluded), or the dashboard contradicts itself.
    assert out[0] == "66"
    assert "partial window" in out[6]
    assert "October 2025" in out[7]
    assert "behind inflation" in out[8]


def test_export_filename_reflects_window_and_dataset():
    result = dashboard.download_csv(1, SERVICES, TIERS, ["y"],
                                    [dashboard._month_index(2022), 195], "monthly")
    assert result["filename"] == "streamflation_monthly_202201_202609.csv"


def test_no_matching_plans_returns_clean_empty_state():
    """Filtering for a combination with no observations must not crash."""
    empty = view(len(MONTHS) - 1, len(MONTHS) - 1, services=["Hulu"], tiers=["add-on"])
    assert empty.summary.empty
    assert empty.monthly.empty
    assert empty.events.empty


def test_csv_export_matches_filtered_event_table():
    """The download must be the same data the timeline and heatmap display."""
    start, end = dashboard._month_index(2022), len(MONTHS) - 1
    expected = view(start, end).events
    csv = export_csv(DATA, SERVICES, TIERS, ["y"], [start, end], MONTHS, "events")
    actual = pd.read_csv(io.StringIO(csv))

    assert len(actual) == len(expected)
    assert set(actual["service_name"]) <= set(SERVICES)
    assert set(actual["tier"]) <= set(TIERS)
    assert actual["effective_date"].min() >= MONTHS[start].strftime("%Y-%m-%d")
    assert actual["effective_date"].max() <= (MONTHS[end] + pd.offsets.MonthEnd(0)).strftime("%Y-%m-%d")


def test_monthly_export_contains_real_prices_and_cpi():
    monthly = pd.read_csv(io.StringIO(
        export_csv(DATA, ["Netflix"], ["no ads"], ["y"], [0, 195], MONTHS, "monthly")))
    assert not monthly.empty
    assert {"month", "service_name", "plan_id", "price", "price_real", "cpi"}.issubset(monthly.columns)
    assert (monthly["price_real"] > 0).all()
    assert (monthly["cpi"] > 0).all()
    assert set(monthly["service_name"]) == {"Netflix"}


def test_plan_growth_export_matches_q1_and_q4b_input():
    start, end = dashboard._month_index(2015), len(MONTHS) - 1
    csv = export_csv(DATA, SERVICES, TIERS, ["y"], [start, end], MONTHS, "plan_growth")
    actual = pd.read_csv(io.StringIO(csv))
    expected = view(start, end).summary
    assert len(actual) == len(expected)
    assert set(actual["plan_id"]) == set(expected["plan_id"])
    assert {"start_price", "end_price", "change_usd", "change_pct"}.issubset(actual.columns)


def test_yoy_export_is_restricted_to_window_years():
    start, end = dashboard._month_index(2022, 6), len(MONTHS) - 1
    actual = pd.read_csv(io.StringIO(
        export_csv(DATA, SERVICES, TIERS, ["y"], [start, end], MONTHS, "yoy")))
    assert set(actual["year"]) == set(range(2022, 2026))
    assert len(actual) == 4


def test_ad_gap_export_restricts_services_and_months():
    start, end = dashboard._month_index(2024), len(MONTHS) - 1
    actual = pd.read_csv(io.StringIO(
        export_csv(DATA, ["Hulu"], TIERS, ["y"], [start, end], MONTHS, "ad_gap")))
    assert set(actual["service_name"]) == {"Hulu"}
    assert actual["month"].min() >= "2024-01-01"


def test_full_and_dark_theme_figures_are_serialisable():
    for theme in ("light", "dark"):
        out = dashboard.update_all(SERVICES, TIERS, [0, 195], ["y"], theme)
        assert len(out[9:]) == 8
        for fig in out[9:]:
            fig.to_json()


def test_download_dict_has_filtered_filename_and_csv_body():
    result = dashboard.download_csv(1, ["Netflix"], ["no ads"], ["y"],
                                    [dashboard._month_index(2022), 195], "events")
    assert result["filename"].startswith("streamflation_events_")
    assert result["filename"].endswith(".csv")
    assert "service_name,plan_id" in result["content"]
