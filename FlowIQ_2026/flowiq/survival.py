"""Kaplan-Meier LOS distribution per patient profile.

Gives the clinical team the discharge probability by day, not just a point
estimate: '62% of similar patients are discharged by day 4, 88% by day 6.'
Profiles are matched on specialty + payer type (the two strongest stratifiers
in the Payer Burden Index analysis); falls back to specialty-only, then to
the whole population when the cohort is thin.
"""
from __future__ import annotations
import pandas as pd
from lifelines import KaplanMeierFitter

MIN_COHORT = 60


class LOSSurvival:
    def __init__(self):
        self.history: pd.DataFrame | None = None

    def fit(self, history: pd.DataFrame) -> "LOSSurvival":
        self.history = history[["specialty", "payer_type",
                                "los_days", "discharged"]].copy()
        return self

    def _cohort(self, specialty: str, payer_type: str) -> tuple[pd.DataFrame, str]:
        h = self.history
        c = h[(h.specialty == specialty) & (h.payer_type == payer_type)]
        if len(c) >= MIN_COHORT:
            return c, f"{specialty} + {payer_type}"
        c = h[h.specialty == specialty]
        if len(c) >= MIN_COHORT:
            return c, f"{specialty} (all payers)"
        return h, "ALL PATIENTS"

    def discharge_curve(self, specialty: str, payer_type: str,
                        horizon_days: int = 14) -> dict:
        cohort, label = self._cohort(specialty, payer_type)
        kmf = KaplanMeierFitter()
        kmf.fit(cohort["los_days"], event_observed=cohort["discharged"])
        days = list(range(1, horizon_days + 1))
        # P(discharged by day d) = 1 - S(d)
        probs = [round(1.0 - float(kmf.survival_function_at_times(d).iloc[0]), 3)
                 for d in days]
        return {
            "cohort": label,
            "n": int(len(cohort)),
            "median_los": round(float(kmf.median_survival_time_), 1),
            "prob_discharged_by_day": dict(zip(days, probs)),
        }
