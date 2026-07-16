"""Expected Discharge Date engine.

Three XGBoost models trained with quantile (pinball) loss at P10 / P50 / P90.
P50 is the Expected Discharge Date. P10-P90 is the confidence band, which is
naturally narrow for simple predictable cases and wide for complex ones —
the model learns this from the data, it is not hand-set.
"""
from __future__ import annotations
import joblib
import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.model_selection import train_test_split
from sklearn.metrics import mean_absolute_error
from .config import (ALL_FEATURES, CATEGORICAL_FEATURES, NUMERIC_FEATURES,
                     TARGET, QUANTILES, RANDOM_STATE)


class EDDModel:
    def __init__(self):
        self.models: dict[str, xgb.XGBRegressor] = {}
        self.category_maps: dict[str, list] = {}
        self.metrics: dict = {}

    # ---------- feature handling ----------
    def _encode(self, df: pd.DataFrame, fit: bool = False) -> pd.DataFrame:
        X = df[ALL_FEATURES].copy()
        for col in CATEGORICAL_FEATURES:
            if fit:
                self.category_maps[col] = sorted(X[col].astype(str).unique())
            cats = pd.CategoricalDtype(categories=self.category_maps[col])
            X[col] = X[col].astype(str).astype(cats)
        for col in NUMERIC_FEATURES:
            X[col] = pd.to_numeric(X[col], errors="coerce")
        return X

    # ---------- training ----------
    def fit(self, history: pd.DataFrame) -> "EDDModel":
        X = self._encode(history, fit=True)
        y = history[TARGET].astype(float)
        X_tr, X_te, y_tr, y_te = train_test_split(
            X, y, test_size=0.2, random_state=RANDOM_STATE)

        for name, q in QUANTILES.items():
            m = xgb.XGBRegressor(
                objective="reg:quantileerror", quantile_alpha=q,
                n_estimators=500, learning_rate=0.05, max_depth=5,
                subsample=0.9, colsample_bytree=0.9,
                enable_categorical=True, tree_method="hist",
                random_state=RANDOM_STATE, n_jobs=-1,
            )
            m.fit(X_tr, y_tr, eval_set=[(X_te, y_te)], verbose=False)
            self.models[name] = m

        p50 = self.models["p50"].predict(X_te)
        p10 = self.models["p10"].predict(X_te)
        p90 = self.models["p90"].predict(X_te)
        self.metrics = {
            "mae_days": round(float(mean_absolute_error(y_te, p50)), 3),
            "coverage_p10_p90": round(float(np.mean((y_te >= p10) & (y_te <= p90))), 3),
            "median_band_width_days": round(float(np.median(p90 - p10)), 2),
            "n_train": len(X_tr), "n_test": len(X_te),
        }
        return self

    # ---------- inference ----------
    def predict(self, patients: pd.DataFrame) -> pd.DataFrame:
        X = self._encode(patients, fit=False)
        out = patients.copy()
        for name, m in self.models.items():
            out[f"los_{name}"] = np.clip(m.predict(X), 0.5, None).round(2)
        # enforce quantile monotonicity
        out["los_p90"] = out[["los_p90", "los_p50"]].max(axis=1)
        out["los_p10"] = out[["los_p10", "los_p50"]].min(axis=1)
        if "admission_ts" in out.columns:
            ts = pd.to_datetime(out["admission_ts"])
            for q in ("p10", "p50", "p90"):
                out[f"edd_{q}"] = ts + pd.to_timedelta(out[f"los_{q}"], unit="D")
        return out

    def feature_importance(self) -> pd.Series:
        imp = self.models["p50"].feature_importances_
        return pd.Series(imp, index=ALL_FEATURES).sort_values(ascending=False)

    # ---------- persistence ----------
    def save(self, path: str):
        joblib.dump({"models": self.models,
                     "category_maps": self.category_maps,
                     "metrics": self.metrics}, path)

    @classmethod
    def load(cls, path: str) -> "EDDModel":
        blob = joblib.load(path)
        obj = cls()
        obj.models, obj.category_maps = blob["models"], blob["category_maps"]
        obj.metrics = blob.get("metrics", {})
        return obj
