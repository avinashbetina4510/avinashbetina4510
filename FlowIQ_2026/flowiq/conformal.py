"""Split-conformal calibration (CQR - Conformalized Quantile Regression).

Wraps the raw XGBoost P10/P90 band and widens or tightens it using a held-out
calibration set so that the final interval carries a distribution-free,
mathematically guaranteed coverage of (1 - alpha). This is the current
state of the art for uncertainty quantification (Romano et al., 2019) and is
the correct answer when a world-class audience asks "how do you know your
interval is right?" — the guarantee holds regardless of model misspecification.
"""
from __future__ import annotations
import numpy as np
import pandas as pd


class ConformalCalibrator:
    def __init__(self, alpha: float = 0.10):
        self.alpha = alpha          # target miscoverage: 0.10 -> 90% guaranteed
        self.q_hat: float = 0.0
        self.verified_coverage: float | None = None

    def fit(self, y_cal: np.ndarray, p10_cal: np.ndarray, p90_cal: np.ndarray):
        """Compute the conformity correction on a calibration split the model
        never trained on."""
        scores = np.maximum(p10_cal - y_cal, y_cal - p90_cal)
        n = len(scores)
        k = int(np.ceil((n + 1) * (1 - self.alpha)))
        self.q_hat = float(np.sort(scores)[min(k, n) - 1])
        return self

    def apply(self, df: pd.DataFrame) -> pd.DataFrame:
        out = df.copy()
        out["los_p10"] = np.clip(out["los_p10"] - self.q_hat, 0.5, None).round(2)
        out["los_p90"] = (out["los_p90"] + self.q_hat).round(2)
        return out

    def verify(self, y_test: np.ndarray, p10: np.ndarray, p90: np.ndarray) -> float:
        lo = np.clip(p10 - self.q_hat, 0.5, None)
        hi = p90 + self.q_hat
        self.verified_coverage = float(np.mean((y_test >= lo) & (y_test <= hi)))
        return self.verified_coverage
