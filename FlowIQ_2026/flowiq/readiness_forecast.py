"""Discharge Readiness Score (0-100, updated 4x daily) and the 48-hour
bed demand forecast.

Forecast approach: expected discharges in the next 24h and 48h are derived
directly from each live patient's own survival-informed discharge
probability, i.e. P(discharge <= t + h | still admitted at t) computed from
the P10/P50/P90 band treated as a lognormal-ish LOS distribution. This is
patient-level and needs no separate time-series model; a Prophet layer can
be added on top for admission-side demand when historical daily admission
counts are available.
"""
from __future__ import annotations
import numpy as np
import pandas as pd
from scipy import stats
from .config import READINESS_WEIGHTS


# ---------- Discharge Readiness Score ----------
def readiness_score(live: pd.DataFrame, now: pd.Timestamp) -> pd.Series:
    now = pd.Timestamp(now)
    los_so_far = ((now - pd.to_datetime(live["admission_ts"]))
                  .dt.total_seconds() / 86400)
    progress = np.clip(los_so_far / live["los_p50"], 0, 1)

    inv_total = live.get("total_investigations", pd.Series(1, index=live.index)).replace(0, 1)
    inv_open = live.get("open_investigations", pd.Series(0, index=live.index))
    inv_complete = np.clip(1 - inv_open / inv_total, 0, 1)

    proc_sched = live.get("procedure_scheduled", pd.Series(0, index=live.index))
    proc_done = live.get("procedure_completed", pd.Series(0, index=live.index))
    proc_complete = np.where(proc_sched == 1, proc_done, 1.0)

    docs = (live.get("summary_completed", 0) + live.get("docs_completed", 0)) / 2.0
    billing = np.where(
        live["payer_type"].astype(str) == "TPA",
        live.get("tpa_approval_received", pd.Series(0, index=live.index)),
        1.0,
    )
    w = READINESS_WEIGHTS
    score = 100 * (w["los_vs_edd"] * progress
                   + w["investigation_complete"] * inv_complete
                   + w["procedure_complete"] * proc_complete
                   + w["documentation_complete"] * docs
                   + w["billing_clear"] * billing)
    return score.round(0).astype(int)


# ---------- 48-hour bed demand / discharge forecast ----------
def _lognorm_params(p10, p50, p90):
    mu = np.log(np.maximum(p50, 0.6))
    z90 = stats.norm.ppf(0.90)
    sigma = np.maximum((np.log(np.maximum(p90, p50 + 0.1)) - mu) / z90, 0.05)
    return mu, sigma


def bed_demand_forecast(live: pd.DataFrame, now: pd.Timestamp) -> dict:
    """Conditional discharge probability per patient over next 24h / 48h,
    aggregated to expected bed releases, hospital-wide and by ward."""
    now = pd.Timestamp(now)
    t = ((now - pd.to_datetime(live["admission_ts"]))
         .dt.total_seconds().values / 86400)
    mu, sigma = _lognorm_params(live["los_p10"].values,
                                live["los_p50"].values,
                                live["los_p90"].values)
    dist = stats.lognorm(s=sigma, scale=np.exp(mu))
    S_t = np.maximum(dist.sf(t), 1e-6)
    p24 = np.clip((dist.cdf(t + 1) - dist.cdf(t)) / S_t, 0, 1)
    p48 = np.clip((dist.cdf(t + 2) - dist.cdf(t)) / S_t, 0, 1)

    df = live.assign(p_discharge_24h=p24.round(3), p_discharge_48h=p48.round(3))
    by_ward = (df.groupby("ward")[["p_discharge_24h", "p_discharge_48h"]]
                 .sum().round(1)
                 .rename(columns={"p_discharge_24h": "expected_beds_24h",
                                  "p_discharge_48h": "expected_beds_48h"}))
    return {
        "expected_discharges_24h": round(float(p24.sum()), 1),
        "expected_discharges_48h": round(float(p48.sum()), 1),
        "by_ward": by_ward,
        "patient_level": df[["patient_id", "ward", "p_discharge_24h",
                             "p_discharge_48h"]],
    }
