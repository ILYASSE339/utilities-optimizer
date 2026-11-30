"""Tests for the v1a model: header balances, capacities, relief path and economics."""
import pytest

from utilities_optimizer.model_v1 import DEFAULT_PARAMS_V1, solve

TOL = 1e-6

# Night case: low steam demand, high non-dispatchable waste-heat steam
NIGHT = {**DEFAULT_PARAMS_V1,
         "demand_hp_t_h": 5, "demand_mp_t_h": 5, "demand_bp_t_h": 5, "whr_t_h": 60}

CASES = {
    "reference": DEFAULT_PARAMS_V1,
    "cheap_power": {**DEFAULT_PARAMS_V1, "price_el_eur_mwh": 50},
    "expensive_power": {**DEFAULT_PARAMS_V1, "price_el_eur_mwh": 150},
    "night": NIGHT,
}


@pytest.fixture(params=list(CASES), ids=list(CASES))
def case(request):
    """Run every physics test on several operating points, not only the reference one."""
    p = CASES[request.param]
    return p, solve(p)


# --- Physics: every header balance closes ------------------------------------

def test_hp_balance(case):
    p, r = case
    inputs = r["B1"] + r["B2"] + p["whr_t_h"]
    outputs = p["demand_hp_t_h"] + r["F_TG1"] + r["F_TG3"] + r["F_V1"]
    assert inputs == pytest.approx(outputs, abs=TOL)


def test_mp_balance(case):
    p, r = case
    inputs = r["F_TG1"] + (1 + p["alpha_v1"]) * r["F_V1"]
    outputs = p["demand_mp_t_h"] + r["F_TG2"] + r["F_V2"]
    assert inputs == pytest.approx(outputs, abs=TOL)


def test_bp_balance(case):
    p, r = case
    inputs = r["F_TG2"] + (1 + p["alpha_v2"]) * r["F_V2"]
    outputs = p["demand_bp_t_h"] + r["F_vent"]
    assert inputs == pytest.approx(outputs, abs=TOL)


def test_el_balance(case):
    p, r = case
    supplied = (p["e_tg1_mwh_t"] * r["F_TG1"] + p["e_tg2_mwh_t"] * r["F_TG2"]
                + p["e_tg3_mwh_t"] * r["F_TG3"] + r["P_buy"])
    assert supplied == pytest.approx(p["demand_el_mw"], abs=TOL)


def test_capacities_respected(case):
    p, r = case
    for var, cap in [("B1", "cap_b1_t_h"), ("B2", "cap_b2_t_h"),
                     ("F_TG1", "cap_tg1_t_h"), ("F_TG2", "cap_tg2_t_h"),
                     ("F_TG3", "cap_tg3_t_h")]:
        assert r[var] <= p[cap] + TOL, var


def test_all_flows_non_negative(case):
    _, r = case
    for name, value in r.items():
        assert value >= -TOL, name


# --- Relief path: prediction 3 ------------------------------------------------

def test_infeasible_without_vent():
    # Excess BP steam and no vent: the BP balance cannot close
    with pytest.raises(RuntimeError):
        solve({**NIGHT, "allow_vent": False})


def test_night_vents_excess_steam():
    # Same night with the vent: feasible, and the excess goes to atmosphere
    assert solve(NIGHT)["F_vent"] > TOL


def test_no_vent_in_reference_case():
    # In normal operation, venting steam that boilers paid for is never optimal
    assert solve(DEFAULT_PARAMS_V1)["F_vent"] == pytest.approx(0, abs=TOL)


# --- Economics: prediction 1 (TG1 vs V1) and TG3 break-even --------------------

def test_valve_preferred_with_cheap_power():
    # Below p* = c1/e1 * a1/(1+a1) ~ 56 EUR/MWh, saving HP steam beats making power
    r = solve(CASES["cheap_power"])
    assert r["F_V1"] > TOL
    assert r["F_TG1"] == pytest.approx(0, abs=TOL)


def test_tg1_preferred_with_reference_price():
    # Above the threshold, MP steam goes through TG1 first
    assert solve(DEFAULT_PARAMS_V1)["F_TG1"] > TOL


def test_condensing_turbine_breakeven():
    # B1 marginal: TG3 pays off above c1 / e3 = 24.6 / 0.223 ~ 110 EUR/MWh
    below = solve({**DEFAULT_PARAMS_V1, "price_el_eur_mwh": 100})
    above = solve({**DEFAULT_PARAMS_V1, "price_el_eur_mwh": 120})
    assert below["F_TG3"] == pytest.approx(0, abs=TOL)
    assert above["F_TG3"] > TOL