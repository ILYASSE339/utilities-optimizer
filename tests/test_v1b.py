"""Tests for the v1b model: hourly balances, equivalence with v1a, shadow prices."""
import pandas as pd
import pytest

from utilities_optimizer.data import generate_week
from utilities_optimizer.model_v1 import DEFAULT_PARAMS_V1
from utilities_optimizer.model_v1 import solve as solve_hour
from utilities_optimizer.model_v1b import PROFILE_COLUMNS, solve

TOL = 1e-6
P = DEFAULT_PARAMS_V1


@pytest.fixture(scope="module")
def week():
    """Solve the reference week once and share it between all tests of this file."""
    return solve(generate_week(seed=42))


# --- Data -----------------------------------------------------------------------

def test_profiles_shape_and_reproducibility():
    a, b = generate_week(seed=42), generate_week(seed=42)
    assert len(a) == 168
    assert list(a.columns) == PROFILE_COLUMNS
    pd.testing.assert_frame_equal(a, b)  # same seed -> same week


# --- Physics: every balance closes at every hour (vectorised with pandas) --------

def test_hp_balance_every_hour(week):
    gap = (week["B1"] + week["B2"] + week["whr_t_h"]
           - week["demand_hp_t_h"] - week["F_TG1"] - week["F_TG3"] - week["F_V1"])
    assert gap.abs().max() < TOL


def test_mp_balance_every_hour(week):
    gap = (week["F_TG1"] + (1 + P["alpha_v1"]) * week["F_V1"]
           - week["demand_mp_t_h"] - week["F_TG2"] - week["F_V2"])
    assert gap.abs().max() < TOL


def test_bp_balance_every_hour(week):
    gap = (week["F_TG2"] + (1 + P["alpha_v2"]) * week["F_V2"]
           - week["demand_bp_t_h"] - week["F_vent"])
    assert gap.abs().max() < TOL


def test_el_balance_every_hour(week):
    gap = (P["e_tg1_mwh_t"] * week["F_TG1"] + P["e_tg2_mwh_t"] * week["F_TG2"]
           + P["e_tg3_mwh_t"] * week["F_TG3"] + week["P_buy"] - week["demand_el_mw"])
    assert gap.abs().max() < TOL


# --- Prediction 1: without coupling between hours, the week = 168 separate hours -

def test_week_equals_sum_of_single_hours(week):
    total = 0.0
    for _, row in generate_week(seed=42).iterrows():
        total += solve_hour({**P, **row.to_dict()})["cost_eur_h"]
    assert week["cost_eur_h"].sum() == pytest.approx(total, rel=1e-9)


# --- Shadow prices ----------------------------------------------------------------

def test_steam_value_equals_b1_cost_when_b1_is_marginal(week):
    # B1 strictly between its bounds and B2 off: one more tonne of HP comes from B1
    b1_marginal = (week["B1"] > 1) & (week["B1"] < P["cap_b1_t_h"] - 1) & (week["B2"] < TOL)
    assert b1_marginal.sum() > 0
    assert (week.loc[b1_marginal, "value_hp_eur_t"] - P["cost_b1_eur_t"]).abs().max() < 1e-6


def test_power_value_equals_grid_price_when_buying(week):
    # While power is bought, one more MWh of demand is bought at the grid price
    buying = week["P_buy"] > TOL
    gap = week.loc[buying, "value_el_eur_mwh"] - week.loc[buying, "price_el_eur_mwh"]
    assert gap.abs().max() < 1e-6