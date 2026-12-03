"""Utilities optimizer — v1b: three-header site over 168 hourly periods (LP)."""
import pandas as pd
import pyomo.environ as pyo
from pyomo.opt import TerminationCondition

from utilities_optimizer.model_v1 import DEFAULT_PARAMS_V1

PROFILE_COLUMNS = ["demand_hp_t_h", "demand_mp_t_h", "demand_bp_t_h",
                   "demand_el_mw", "whr_t_h", "price_el_eur_mwh"]


def build_model(profiles: pd.DataFrame, p: dict = DEFAULT_PARAMS_V1) -> pyo.ConcreteModel:
    m = pyo.ConcreteModel()
    m.T = pyo.Set(initialize=range(len(profiles)), ordered=True)
    # Time series as {t: value} dictionaries
    d = {c: dict(enumerate(profiles[c])) for c in PROFILE_COLUMNS}

    # Variables, one per hour
    m.B1 = pyo.Var(m.T, bounds=(0, p["cap_b1_t_h"]))
    m.B2 = pyo.Var(m.T, bounds=(0, p["cap_b2_t_h"]))
    m.F_TG1 = pyo.Var(m.T, bounds=(0, p["cap_tg1_t_h"]))
    m.F_TG2 = pyo.Var(m.T, bounds=(0, p["cap_tg2_t_h"]))
    m.F_TG3 = pyo.Var(m.T, bounds=(0, p["cap_tg3_t_h"]))
    m.F_V1 = pyo.Var(m.T, bounds=(0, None))
    m.F_V2 = pyo.Var(m.T, bounds=(0, None))
    m.F_vent = pyo.Var(m.T, bounds=(0, None if p["allow_vent"] else 0))
    m.P_buy = pyo.Var(m.T, bounds=(0, None))

    def hp_rule(m, t):
        return m.B1[t] + m.B2[t] + d["whr_t_h"][t] == d["demand_hp_t_h"][t] + m.F_TG1[t] + m.F_TG3[t] + m.F_V1[t]
    m.balance_hp = pyo.Constraint(m.T, rule=hp_rule)

    def mp_rule(m, t):
        return m.F_TG1[t] + (1 + p["alpha_v1"]) * m.F_V1[t] == d["demand_mp_t_h"][t] + m.F_TG2[t]+ m.F_V2[t]
    m.balance_mp = pyo.Constraint(m.T, rule=mp_rule)

    def bp_rule(m, t):
        return m.F_TG2[t] + (1 + p["alpha_v2"]) * m.F_V2[t] == d["demand_bp_t_h"][t] + m.F_vent[t]
    m.balance_bp = pyo.Constraint(m.T, rule=bp_rule)

    def el_rule(m, t):
        return p["e_tg1_mwh_t"] * m.F_TG1[t] + p["e_tg2_mwh_t"] * m.F_TG2[t] + p["e_tg3_mwh_t"] * m.F_TG3[t] + m.P_buy[t] == d["demand_el_mw"][t]
    m.balance_el = pyo.Constraint(m.T, rule=el_rule)

    m.cost = pyo.Objective(expr=sum( p["cost_b1_eur_t"] * m.B1[t] + p["cost_b2_eur_t"] * m.B2[t] + d["price_el_eur_mwh"][t] * m.P_buy[t] for t in m.T), sense=pyo.minimize)
    return m


VARIABLES = ["B1", "B2", "F_TG1", "F_V1", "F_TG2", "F_V2", "F_TG3", "F_vent", "P_buy"]


def solve(profiles: pd.DataFrame, p: dict = DEFAULT_PARAMS_V1) -> pd.DataFrame:
    """Solve the week and return one row per hour: profiles + optimal flows + hourly cost."""
    m = build_model(profiles, p)
    m.dual = pyo.Suffix(direction=pyo.Suffix.IMPORT)  # ask the solver for shadow prices
    res = pyo.SolverFactory("appsi_highs").solve(m, load_solutions=False)
    tc = res.solver.termination_condition
    if tc != TerminationCondition.optimal:
        raise RuntimeError(f"Model not solved to optimality: {tc}")
    m.solutions.load_from(res)

    out = profiles.copy()
    for name in VARIABLES:
        var = getattr(m, name)
        out[name] = [pyo.value(var[t]) for t in m.T]
    out["cost_eur_h"] = (p["cost_b1_eur_t"] * out["B1"] + p["cost_b2_eur_t"] * out["B2"]
                         + out["price_el_eur_mwh"] * out["P_buy"])
    # Shadow prices: marginal value of one more unit of demand at each header / on the bus
    out["value_hp_eur_t"] = [m.dual[m.balance_hp[t]] for t in m.T]
    out["value_mp_eur_t"] = [m.dual[m.balance_mp[t]] for t in m.T]
    out["value_bp_eur_t"] = [m.dual[m.balance_bp[t]] for t in m.T]
    out["value_el_eur_mwh"] = [m.dual[m.balance_el[t]] for t in m.T]
    return out