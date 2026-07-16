"""Two intelligence add-ons.

1. 30-day readmission risk: gradient-boosted classifier on the same admission
   profile plus realized LOS. Flags high-risk discharges so the discharge is
   not just fast but safe — the counterweight metric every clinical audience
   asks for when you optimize LOS.

2. Nursing-note delay signal: transparent lexicon-based NLP over unstructured
   nursing notes that surfaces social/non-clinical delay signals the four
   structured detectors cannot see (family not ready, transport, finance
   counseling). Deliberately interpretable: every flag cites the exact phrase
   that triggered it. A transformer model can replace the lexicon later; the
   interface stays identical.
"""
from __future__ import annotations
import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.model_selection import train_test_split
from sklearn.metrics import roc_auc_score
from .config import ALL_FEATURES, CATEGORICAL_FEATURES, RANDOM_STATE


# ---------------- 30-day readmission risk ----------------
class ReadmissionModel:
    def __init__(self):
        self.model: xgb.XGBClassifier | None = None
        self.category_maps: dict = {}
        self.auc: float | None = None

    def _encode(self, df, fit=False):
        X = df[ALL_FEATURES + ["los_days"]].copy()
        for c in CATEGORICAL_FEATURES:
            if fit:
                self.category_maps[c] = sorted(X[c].astype(str).unique())
            X[c] = X[c].astype(str).astype(
                pd.CategoricalDtype(categories=self.category_maps[c]))
        return X

    def fit(self, history: pd.DataFrame) -> "ReadmissionModel":
        h = history.copy()
        if "readmitted_30d" not in h.columns:
            # synthetic label: risk rises with age, comorbidity, long LOS
            rng = np.random.default_rng(RANDOM_STATE)
            logit = (-3.4 + 0.045 * (h.age - 50) + 0.65 * h.comorbidity_count
                     + 0.15 * (h.los_days - h.los_days.mean())
                     + np.where(h.admission_source == "ICU", 0.8, 0.0)
                     + np.where(h.payer_type == "GOVT_SCHEME", 0.4, 0.0))
            h["readmitted_30d"] = (rng.random(len(h)) <
                                   1 / (1 + np.exp(-logit))).astype(int)
        X = self._encode(h, fit=True)
        y = h["readmitted_30d"]
        X_tr, X_te, y_tr, y_te = train_test_split(
            X, y, test_size=0.2, random_state=RANDOM_STATE, stratify=y)
        self.model = xgb.XGBClassifier(
            n_estimators=400, learning_rate=0.05, max_depth=4,
            enable_categorical=True, tree_method="hist",
            random_state=RANDOM_STATE, n_jobs=-1, eval_metric="auc")
        self.model.fit(X_tr, y_tr, verbose=False)
        self.auc = round(float(roc_auc_score(y_te, self.model.predict_proba(X_te)[:, 1])), 3)
        return self

    def predict(self, live: pd.DataFrame) -> np.ndarray:
        df = live.copy()
        if "los_days" not in df.columns:
            df["los_days"] = df["los_p50"]
        X = self._encode(df, fit=False)
        return self.model.predict_proba(X)[:, 1].round(3)


# ---------------- Nursing-note NLP signal ----------------
NOTE_LEXICON = {
    "FAMILY_NOT_READY":     ["family not ready", "attendant unavailable",
                             "relatives yet to arrive", "awaiting family decision"],
    "TRANSPORT_PENDING":    ["ambulance not arranged", "transport pending",
                             "awaiting vehicle", "pickup not confirmed"],
    "FINANCIAL_COUNSELING": ["payment discussion", "estimate concern",
                             "financial counseling", "bill dispute"],
    "PLACEMENT_ISSUE":      ["home care not arranged", "rehab bed awaited",
                             "step-down unavailable", "nursing home"],
}


def scan_notes(notes: pd.Series) -> pd.DataFrame:
    """Returns per-patient social delay flags with the triggering phrase."""
    rows = []
    for text in notes.fillna(""):
        low = text.lower()
        hits = []
        for flag, phrases in NOTE_LEXICON.items():
            for p in phrases:
                if p in low:
                    hits.append({"flag": flag, "evidence": p})
                    break
        rows.append(hits)
    return pd.DataFrame({"note_flags": rows})
