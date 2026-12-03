"""Synthetic one-week hourly profiles for the v1b model."""
import numpy as np
import pandas as pd


def generate_week(seed: int = 42, start: str = "2026-01-05") -> pd.DataFrame:
    """Return 168 hourly rows: steam demands, power demand, waste heat and grid price."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=168, freq="h")
    hour = np.asarray(idx.hour)
    weekend = np.asarray(idx.day_of_week) >= 5

    # Production intensity: day shift 06-22h, reduced at weekends
    day = ((hour >= 6) & (hour < 22)).astype(float)
    activity = np.where(weekend, 0.55, 1.0) * (0.6 + 0.4 * day)

    def noisy(base, sd):
        return base * activity * (1 + rng.normal(0, sd, 168))

    df = pd.DataFrame(index=idx)
    df.index.name = "timestamp"
    df["demand_hp_t_h"] = noisy(22, 0.04)
    df["demand_mp_t_h"] = noisy(42, 0.04)
    df["demand_bp_t_h"] = noisy(32, 0.05)
    df["demand_el_mw"] = noisy(12, 0.03)
    # Waste heat: process-driven, nearly constant, one 8-hour reduced-rate period on Wednesday
    whr = 30 * (1 + rng.normal(0, 0.02, 168))
    whr[(np.asarray(idx.day_of_week) == 2) & (hour >= 8) & (hour < 16)] *= 0.5
    df["whr_t_h"] = whr
    # Day-ahead-like price: night trough, morning and evening peaks, midday solar dip
    shape = (60
             + 45 * np.exp(-((hour - 8) / 2.0) ** 2)
             - 20 * np.exp(-((hour - 13) / 2.5) ** 2)
             + 80 * np.exp(-((hour - 19) / 2.0) ** 2))
    df["price_el_eur_mwh"] = np.where(weekend, 0.8, 1.0) * shape + rng.normal(0, 5, 168)
    return df.round(2)