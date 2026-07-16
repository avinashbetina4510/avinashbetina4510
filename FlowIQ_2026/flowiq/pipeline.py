"""FlowIQ v2 orchestrator.

    fiq = FlowIQ().train(history_df)            # trains EDD + conformal + readmission + KM
    scored = fiq.admit(new_admissions_df)       # conformally guaranteed EDD band
    curve  = fiq.discharge_curve("ONCOLOGY","TPA")
    board  = fiq.ward_snapshot(live_df, now)    # full command-center payload
    fiq.export_snapshot(board, "snapshot.json") # feeds the dashboard / API
"""
from __future__ import annotations
import json
import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split
from .edd_model import EDDModel
from .survival import LOSSurvival
from .conformal import ConformalCalibrator
from .clinical_addons import ReadmissionModel, scan_notes
from . import delay_engine, readiness_forecast
from .config import RANDOM_STATE, TARGET

ARPOB_INR_PER_DAY = 65572  # Apollo Q4 FY25 average revenue per occupied bed day


class FlowIQ:
    def __init__(self, coverage_target: float = 0.90):
        self.edd = EDDModel()
        self.surv = LOSSurvival()
        self.conformal = ConformalCalibrator(alpha=1 - coverage_target)
        self.readmit = ReadmissionModel()

    # ---------- lifecycle ----------
    def train(self, history: pd.DataFrame) -> "FlowIQ":
        train_df, cal_df = train_test_split(
            history, test_size=0.15, random_state=RANDOM_STATE)
        self.edd.fit(train_df)
        raw_cal = self.edd.predict(cal_df)
        self.conformal.fit(cal_df[TARGET].values,
                           raw_cal["los_p10"].values, raw_cal["los_p90"].values)
        # verify guarantee on an untouched slice
        _, verify_df = train_test_split(train_df, test_size=0.2,
                                        random_state=RANDOM_STATE + 1)
        raw_v = self.edd.predict(verify_df)
        self.conformal.verify(verify_df[TARGET].values,
                              raw_v["los_p10"].values, raw_v["los_p90"].values)
        self.surv.fit(history)
        self.readmit.fit(history)
        self._history = history
        return self

    def save(self, path: str):
        self.edd.save(path)

    # ---------- Step 1: admission profiling (calibrated) ----------
    def admit(self, patients: pd.DataFrame) -> pd.DataFrame:
        scored = self.edd.predict(patients)
        scored = self.conformal.apply(scored)
        if "admission_ts" in scored.columns:
            ts = pd.to_datetime(scored["admission_ts"])
            for q in ("p10", "p50", "p90"):
                scored[f"edd_{q}"] = ts + pd.to_timedelta(scored[f"los_{q}"], unit="D")
        return scored

    # ---------- Step 2: survival distribution ----------
    def discharge_curve(self, specialty: str, payer_type: str, horizon: int = 14):
        return self.surv.discharge_curve(specialty, payer_type, horizon)

    # ---------- Steps 3-7: live command center ----------
    def ward_snapshot(self, live: pd.DataFrame, now) -> dict:
        now = pd.Timestamp(now)
        scored = self.admit(live)
        scored = delay_engine.evaluate(scored, now)
        scored["readiness_score"] = readiness_forecast.readiness_score(scored, now)
        scored["readmission_risk"] = self.readmit.predict(scored)
        if "nursing_notes" in scored.columns:
            scored["note_flags"] = scan_notes(scored["nursing_notes"])["note_flags"].values
        else:
            scored["note_flags"] = [[] for _ in range(len(scored))]
        forecast = readiness_forecast.bed_demand_forecast(scored, now)

        delayed_mask = scored["delay_reasons"] != "ON_TRACK"
        excess_days = np.clip(scored["hours_past_edd"] / 24.0, 0, None)
        scored["revenue_at_risk_inr"] = (excess_days * ARPOB_INR_PER_DAY
                                         ).round(0).astype(int)

        return {
            "as_of": str(now),
            "census": len(scored),
            "on_track": int((~delayed_mask).sum()),
            "delayed": int(delayed_mask.sum()),
            "revenue_at_risk_inr": int(scored["revenue_at_risk_inr"].sum()),
            "discharge_executive_queue": scored.loc[
                scored["delay_reasons"].str.contains("UNCLASSIFIED"),
                "patient_id"].tolist(),
            "expected_discharges_24h": forecast["expected_discharges_24h"],
            "expected_discharges_48h": forecast["expected_discharges_48h"],
            "beds_by_ward": forecast["by_ward"],
            "patient_probs": forecast["patient_level"],
            "board": scored,
            "model_card": {
                "edd_mae_days": self.edd.metrics.get("mae_days"),
                "conformal_target_coverage": round(1 - self.conformal.alpha, 2),
                "conformal_verified_coverage": round(self.conformal.verified_coverage or 0, 3),
                "conformal_correction_days": round(self.conformal.q_hat, 2),
                "readmission_auc": self.readmit.auc,
                "n_training_episodes": int(len(self._history)),
            },
        }

    # ---------- export for dashboard / API ----------
    def export_snapshot(self, snap: dict, path: str):
        b = snap["board"]
        payload = {
            "as_of": snap["as_of"],
            "kpis": {
                "census": snap["census"], "on_track": snap["on_track"],
                "delayed": snap["delayed"],
                "revenue_at_risk_inr": snap["revenue_at_risk_inr"],
                "expected_discharges_24h": snap["expected_discharges_24h"],
                "expected_discharges_48h": snap["expected_discharges_48h"],
            },
            "model_card": snap["model_card"],
            "beds_by_ward": snap["beds_by_ward"].reset_index().to_dict("records"),
            "discharge_executive_queue": snap["discharge_executive_queue"],
            "patients": [],
            "curves": {},
        }
        probs = snap["patient_probs"].set_index("patient_id")
        from .readiness_forecast import _lognorm_params
        import numpy as _np
        mu_all, sg_all = _lognorm_params(b["los_p10"].values,
                                         b["los_p50"].values,
                                         b["los_p90"].values)
        b = b.assign(_mu=mu_all, _sigma=sg_all)
        for _, r in b.iterrows():
            payload["patients"].append({
                "id": r["patient_id"], "ward": r["ward"],
                "specialty": r["specialty"], "diagnosis": r["diagnosis_group"],
                "payer": r["payer_type"], "age": int(r["age"]),
                "comorbidities": int(r["comorbidity_count"]),
                "admitted": str(pd.Timestamp(r["admission_ts"]).round("min")),
                "los_p10": float(r["los_p10"]), "los_p50": float(r["los_p50"]),
                "los_p90": float(r["los_p90"]),
                "edd": str(pd.Timestamp(r["edd_p50"]).round("min")),
                "hours_past_edd": float(r["hours_past_edd"]),
                "readiness": int(r["readiness_score"]),
                "delay_reasons": ([] if r["delay_reasons"] == "ON_TRACK"
                                  else r["delay_reasons"].split("|")),
                "escalation": r["escalation_level"],
                "readmission_risk": float(r["readmission_risk"]),
                "note_flags": r["note_flags"],
                "revenue_at_risk_inr": int(r["revenue_at_risk_inr"]),
                "p_discharge_24h": float(probs.loc[r["patient_id"], "p_discharge_24h"]),
                "p_discharge_48h": float(probs.loc[r["patient_id"], "p_discharge_48h"]),
                "mu": round(float(r["_mu"]), 4), "sigma": round(float(r["_sigma"]), 4),
                "ops": {k: int(r.get(k, 0)) for k in (
                    "total_investigations", "open_investigations",
                    "billing_initiated", "tpa_approval_received",
                    "discharge_decided", "summary_completed", "docs_completed",
                    "procedure_scheduled", "procedure_completed")}
                | {"oldest_pending_result_hours":
                   float(r.get("oldest_pending_result_hours", 0))},
            })
        for spec in b["specialty"].unique():
            for payer in ("TPA", "CASH"):
                c = self.discharge_curve(spec, payer, horizon=14)
                payload["curves"][f"{spec}|{payer}"] = c
        with open(path, "w") as f:
            json.dump(payload, f, default=str)
        return payload
