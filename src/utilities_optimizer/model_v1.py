"""Utilities optimizer — v1a: three-header site, single period (LP)."""
import pyomo.environ as pyo
from pyomo.opt import TerminationCondition

DEFAULT_PARAMS_V1 = {
    "demand_hp_t_h": 20, "demand_mp_t_h": 40, "demand_bp_t_h": 30,
    "demand_el_mw": 12,
    "whr_t_h": 30,
    "cost_b1_eur_t": 24.6, "cap_b1_t_h": 80,
    "cost_b2_eur_t": 32.0, "cap_b2_t_h": 60,
    "e_tg1_mwh_t": 0.065, "cap_tg1_t_h": 50,
    "e_tg2_mwh_t": 0.047, "cap_tg2_t_h": 40,
    "e_tg3_mwh_t": 0.223, "cap_tg3_t_h": 30,
    "alpha_v1": 0.170, "alpha_v2": 0.075,
    "price_el_eur_mwh": 90,
    "allow_vent": True,
}


def build_model(p: dict) -> pyo.ConcreteModel:
    m = pyo.ConcreteModel()

    # Decision variables (t/h and MW), all non-negative
    m.B1 = pyo.Var(bounds=(0, p["cap_b1_t_h"]))
    m.B2 = pyo.Var(bounds=(0, p["cap_b2_t_h"]))
    m.F_TG1 = pyo.Var(bounds=(0, p["cap_tg1_t_h"]))
    m.F_TG2 = pyo.Var(bounds=(0, p["cap_tg2_t_h"]))
    m.F_TG3 = pyo.Var(bounds=(0, p["cap_tg3_t_h"]))
    m.F_V1 = pyo.Var(bounds=(0, None))
    m.F_V2 = pyo.Var(bounds=(0, None))
    m.F_vent = pyo.Var(bounds=(0, None if p["allow_vent"] else 0))
    m.P_buy = pyo.Var(bounds=(0, None))

    # Header balances: inputs == outputs
    m.balance_hp = pyo.Constraint(
        expr=m.B1 + m.B2 + p["whr_t_h"]
        == p["demand_hp_t_h"] + m.F_TG1 + m.F_TG3 + m.F_V1
    )
    m.balance_mp = pyo.Constraint(
        expr=m.F_TG1 + (1 + p["alpha_v1"]) * m.F_V1
        == p["demand_mp_t_h"] + m.F_TG2 + m.F_V2
    )
    m.balance_bp = pyo.Constraint(
        expr=m.F_TG2 + (1 + p["alpha_v2"]) * m.F_V2
        == p["demand_bp_t_h"] + m.F_vent
    )
    m.balance_el = pyo.Constraint(
        expr=p["e_tg1_mwh_t"] * m.F_TG1
        + p["e_tg2_mwh_t"] * m.F_TG2
        + p["e_tg3_mwh_t"] * m.F_TG3
        + m.P_buy
        == p["demand_el_mw"]
    )

    # Objective: hourly operating cost (EUR/h); waste-heat steam is free
    m.cost = pyo.Objective(
        expr=p["cost_b1_eur_t"] * m.B1
        + p["cost_b2_eur_t"] * m.B2
        + p["price_el_eur_mwh"] * m.P_buy,
        sense=pyo.minimize,
    )
    return m


def solve(p: dict = DEFAULT_PARAMS_V1) -> dict:
    m = build_model(p)
    res = pyo.SolverFactory("appsi_highs").solve(m, load_solutions=False)
    tc = res.solver.termination_condition
    if tc != TerminationCondition.optimal:
        raise RuntimeError(f"Model not solved to optimality: {tc}")
    m.solutions.load_from(res)
    result = {v.name: pyo.value(v) for v in m.component_objects(pyo.Var)}
    result["cost_eur_h"] = pyo.value(m.cost)
    return result