"""Tests for the v1c MILP: on/off logic, start-ups, link with v1b and the four predictions."""
import pytest

from utilities_optimizer.data import generate_week
from utilities_optimizer.model_v1 import DEFAULT_PARAMS_V1 as P
from utilities_optimizer.model_v1b import solve as solve_v1b
from utilities_optimizer.model_v1c import BOILERS, CAPACITY_KEY, DEFAULT_COMMITMENT, solve

TOL = 1e-6
UC = DEFAULT_COMMITMENT


@pytest.fixture(scope="module")
def week():
    return solve(generate_week(seed=42))


@pytest.fixture(scope="module")
def week_lp():
    return solve_v1b(generate_week(seed=42))


# --- Physics: balances still close at every hour ------------------------------------

def test_hp_balance_every_hour(week):
    gap = (week["B1"] + week["B2"] + week["whr_t_h"]
           - week["demand_hp_t_h"] - week["F_TG1"] - week["F_TG3"] - week["F_V1"])
    assert gap.abs().max() < TOL


def test_el_balance_every_hour(week):
    gap = (P["e_tg1_mwh_t"] * week["F_TG1"] + P["e_tg2_mwh_t"] * week["F_TG2"]
           + P["e_tg3_mwh_t"] * week["F_TG3"] + week["P_buy"] - week["demand_el_mw"])
    assert gap.abs().max() < TOL


# --- On/off logic ----------------------------------------------------------------------

@pytest.mark.parametrize("b", BOILERS)
def test_off_means_zero_output(week, b):
    assert (week.loc[week[f"on_{b}"] == 0, b].abs() < TOL).all()


@pytest.mark.parametrize("b", BOILERS)
def test_on_means_between_min_load_and_capacity(week, b):
    running = week.loc[week[f"on_{b}"] == 1, b]
    cap = P[CAPACITY_KEY[b]]
    assert (running >= UC["min_load_frac"][b] * cap - TOL).all()
    assert (running <= cap + TOL).all()


@pytest.mark.parametrize("b", BOILERS)
def test_start_flag_matches_off_to_on_transitions(week, b):
    state = week[f"on_{b}"]
    previous = state.shift(1, fill_value=UC["initial_on"][b])
    expected_starts = ((previous == 0) & (state == 1)).astype(int)
    assert (week[f"start_{b}"] == expected_starts).all()


def test_start_cost_accounting(week):
    expected = sum(UC["start_cost_eur"][b] * week[f"start_{b}"].sum() for b in BOILERS)
    assert week["start_cost_eur"].sum() == pytest.approx(expected)


# --- Prediction 1: adding constraints can only raise the minimum ---------------------

def test_milp_cost_not_below_lp(week, week_lp):
    assert week["cost_eur_h"].sum() >= week_lp["cost_eur_h"].sum() - TOL


def test_free_start_and_no_min_load_gives_back_lp(week_lp):
    relaxed = {"min_load_frac": {"B1": 0.0, "B2": 0.0},
               "start_cost_eur": {"B1": 0.0, "B2": 0.0},
               "initial_on": UC["initial_on"]}
    cost = solve(generate_week(seed=42), uc=relaxed)["cost_eur_h"].sum()
    assert cost == pytest.approx(week_lp["cost_eur_h"].sum(), rel=1e-6)


# --- Predictions 2 to 4 -----------------------------------------------------------------

def test_b2_never_started_for_marginal_gains(week, week_lp):
    assert (week_lp["B2"] > TOL).sum() > 0      # v1b used B2 for a few hours
    assert week["start_B2"].sum() == 0          # v1c does not pay 1000 EUR for it


def test_b1_stopped_over_weekend_nights(week):
    weekend_night = (week.index.day_of_week >= 5) & (week.index.hour < 5)
    assert (week.loc[weekend_night, "on_B1"] == 0).all()


def test_condensing_turbine_runs_more_with_min_load(week, week_lp):
    assert (week["F_TG3"] > TOL).sum() > (week_lp["F_TG3"] > TOL).sum()