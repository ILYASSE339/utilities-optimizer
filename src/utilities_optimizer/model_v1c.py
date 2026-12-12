"""Utilities optimizer — v1c: v1b + boiler on/off, minimum load and start-up costs (MILP)."""
import pandas as pd
import pyomo.environ as pyo
from pyomo.opt import TerminationCondition

from utilities_optimizer.model_v1 import DEFAULT_PARAMS_V1
from utilities_optimizer.model_v1b import VARIABLES
from utilities_optimizer.model_v1b import build_model as build_model_v1b

BOILERS = ["B1", "B2"]

DEFAULT_COMMITMENT = {
    "min_load_frac": {"B1": 0.4, "B2": 0.4},        # beta_b, fraction of capacity
    "start_cost_eur": {"B1": 1500.0, "B2": 1000.0},  # C_b^start
    "initial_on": {"B1": 1, "B2": 0},               # y_b^init, state before the week
}
CAPACITY_KEY = {"B1": "cap_b1_t_h", "B2": "cap_b2_t_h"}
COST_KEY = {"B1": "cost_b1_eur_t", "B2": "cost_b2_eur_t"}


def build_model(profiles: pd.DataFrame, p: dict = DEFAULT_PARAMS_V1,
                uc: dict = DEFAULT_COMMITMENT) -> pyo.ConcreteModel:
    # 1. Start from the v1b model: same variables, same four balances, same capacities
    m = build_model_v1b(profiles, p)
    m.U = pyo.Set(initialize=BOILERS)
    boiler = {"B1": m.B1, "B2": m.B2}

    # 2. New variables: on/off state (binary) and start-up indicator (continuous in [0, 1])
    m.y = pyo.Var(m.U, m.T, domain=pyo.Binary)
    m.s = pyo.Var(m.U, m.T, bounds=(0, 1))

    # 3. Minimum load and capacity linked to the on/off state
    def min_load_rule(m, b, t):
        return boiler[b][t] >= uc["min_load_frac"][b] * p[CAPACITY_KEY[b]] * m.y[b, t]
    m.min_load = pyo.Constraint(m.U, m.T, rule=min_load_rule)

    def max_load_rule(m, b, t):
        return boiler[b][t] <= p[CAPACITY_KEY[b]] * m.y[b, t]
    m.max_load = pyo.Constraint(m.U, m.T, rule=max_load_rule)

    # 4. Start-up: s >= y(t) - y(t-1), with the initial state for t = 0
    def start_rule(m, b, t):
        previous = m.y[b, t - 1] if t > 0 else uc["initial_on"][b]
        return m.s[b, t] >= m.y[b, t] - previous
    m.start = pyo.Constraint(m.U, m.T, rule=start_rule)

    # 5. Objective: v1b cost + start-up costs
    m.cost.deactivate()
    m.total_cost = pyo.Objective(
        expr=m.cost.expr + sum(uc["start_cost_eur"][b] * m.s[b, t] for b in m.U for t in m.T),
        sense=pyo.minimize,
    )
    return m


def _check(res) -> None:
    tc = res.solver.termination_condition
    if tc != TerminationCondition.optimal:
        raise RuntimeError(f"Model not solved to optimality: {tc}")


def solve(profiles: pd.DataFrame, p: dict = DEFAULT_PARAMS_V1,
          uc: dict = DEFAULT_COMMITMENT, mip_gap: float = 1e-6) -> pd.DataFrame:
    """Solve the week as a MILP; return one row per hour with flows, states, start-ups and costs."""
    m = build_model(profiles, p, uc)
    solver = pyo.SolverFactory("appsi_highs")
    solver.config.mip_gap = mip_gap
    res = solver.solve(m, load_solutions=False)
    _check(res)
    m.solutions.load_from(res)

    out = profiles.copy()
    for name in VARIABLES:
        var = getattr(m, name)
        out[name] = [pyo.value(var[t]) for t in m.T]
    for b in BOILERS:
        out[f"on_{b}"] = [round(pyo.value(m.y[b, t])) for t in m.T]
        out[f"start_{b}"] = [round(pyo.value(m.s[b, t])) for t in m.T]
    out["start_cost_eur"] = sum(uc["start_cost_eur"][b] * out[f"start_{b}"] for b in BOILERS)
    out["cost_eur_h"] = (sum(p[COST_KEY[b]] * out[b] for b in BOILERS)
                         + out["price_el_eur_mwh"] * out["P_buy"] + out["start_cost_eur"])

    # A MILP has no shadow prices. Standard practice: fix the on/off decisions,
    # re-solve the remaining LP, and read the duals of this "dispatch" problem.
    for b in BOILERS:
        for t in m.T:
            state = round(pyo.value(m.y[b, t]))
            m.y[b, t].domain = pyo.UnitInterval  # no longer integer: the problem becomes an LP
            m.y[b, t].fix(state)
            m.s[b, t].fix(round(pyo.value(m.s[b, t])))
    m.dual = pyo.Suffix(direction=pyo.Suffix.IMPORT)
    res = pyo.SolverFactory("appsi_highs").solve(m, load_solutions=False)
    _check(res)
    m.solutions.load_from(res)
    out["value_hp_eur_t"] = [m.dual[m.balance_hp[t]] for t in m.T]
    return out