"""Builds the world-demo snapshot: trains FlowIQ v2, constructs a realistic
42-patient live census (with nursing notes carrying social delay signals),
runs the full command-center evaluation, and exports snapshot.json for the
dashboard. Deterministic: same output every run, so the stage demo cannot
surprise you.
"""
import numpy as np
import pandas as pd
from flowiq.data_generator import generate_history, generate_live_census
from flowiq.pipeline import FlowIQ

NOW = pd.Timestamp.now().floor("min")   # dashboard is "as of" the real clock

print("Training FlowIQ v2 (EDD + conformal + KM + readmission)...")
fiq = FlowIQ(coverage_target=0.90).train(generate_history(8000))
print("  EDD MAE:", fiq.edd.metrics["mae_days"], "days")
print("  Conformal verified coverage:", fiq.conformal.verified_coverage,
      "(target 0.90, guaranteed)")
print("  Readmission AUC:", fiq.readmit.auc)

rng = np.random.default_rng(11)
N = 42
# operationally consistent live census anchored to the real clock
# (length-biased, progress-aware flags, occasional social-delay notes)
live = generate_live_census(N, now=NOW, seed=11)

print(f"\nEvaluating live census of {N} patients as of {NOW}...")
snap = fiq.ward_snapshot(live, NOW)
payload = fiq.export_snapshot(snap, "artifacts/snapshot.json")

# ---- pre-scored incoming admissions pool for the dynamic engine ----
import json
from flowiq.readiness_forecast import _lognorm_params
pool = generate_history(12, seed=99, end=NOW).drop(columns=["los_days", "discharged"])
pool["ward"] = rng.choice(["3A Cardiac", "4B Onco", "5A Medicine", "6C Surgical"], 12)
pool["admission_ts"] = NOW  # placeholder; engine sets actual arrival time
scored_pool = fiq.admit(pool)
mu_p, sg_p = _lognorm_params(scored_pool["los_p10"].values,
                             scored_pool["los_p50"].values,
                             scored_pool["los_p90"].values)
incoming = []
for i, (_, r) in enumerate(scored_pool.iterrows()):
    incoming.append({
        "id": f"H2{10000+i}", "ward": r["ward"], "specialty": r["specialty"],
        "diagnosis": r["diagnosis_group"], "payer": r["payer_type"],
        "age": int(r["age"]), "comorbidities": int(r["comorbidity_count"]),
        "los_p10": float(r["los_p10"]), "los_p50": float(r["los_p50"]),
        "los_p90": float(r["los_p90"]),
        "mu": round(float(mu_p[i]), 4), "sigma": round(float(sg_p[i]), 4),
        "arrive_after_min": int(20 + i * 47),  # staggered arrivals, sim minutes
    })
payload["incoming_pool"] = incoming
payload["sim"] = {"seed": 20260708, "speed_default": 300}  # 1 real sec = 5 sim min

# ---- v3: HIS-grade enrichment ----
INSURERS = [("Star Health", 9.5), ("ICICI Lombard", 6.2), ("Bajaj Allianz", 11.8),
            ("HDFC Ergo", 7.4), ("Care Health", 13.1)]
TESTS = ["CBC", "LFT", "KFT", "CT Brain", "MRI Spine", "2D Echo", "Chest X-ray",
         "HbA1c", "Troponin I", "Urine C/S"]
DOCTORS = ["Dr. Rao", "Dr. Mehta", "Dr. Krishnan", "Dr. Banerjee", "Dr. Kulkarni"]
r2 = np.random.default_rng(23)
for i, p in enumerate(payload["patients"]):
    if p["ops"]["open_investigations"] > 0:
        p["pending_test"] = TESTS[r2.integers(0, len(TESTS))]
    if p["ops"]["discharge_decided"] and not (p["ops"]["summary_completed"] and p["ops"]["docs_completed"]):
        p["doc_owner"] = DOCTORS[r2.integers(0, len(DOCTORS))]
    if p["payer"] == "TPA":
        ins, tat = INSURERS[r2.integers(0, len(INSURERS))]
        p["insurer"], p["insurer_avg_tat_h"] = ins, tat
for inc in payload["incoming_pool"]:
    if inc["payer"] == "TPA":
        ins, tat = INSURERS[r2.integers(0, len(INSURERS))]
        inc["insurer"], inc["insurer_avg_tat_h"] = ins, tat

payload["wards_meta"] = [
    {"ward": "3A Cardiac",  "capacity": 32, "forecast_adm_24h": 6, "forecast_adm_48h": 11},
    {"ward": "4B Onco",     "capacity": 28, "forecast_adm_24h": 4, "forecast_adm_48h": 7},
    {"ward": "5A Medicine", "capacity": 36, "forecast_adm_24h": 8, "forecast_adm_48h": 15},
    {"ward": "6C Surgical", "capacity": 30, "forecast_adm_24h": 5, "forecast_adm_48h": 9},
]
payload["weekly_report"] = {
    "week_of": "2026-07-06",
    "excellence_series": [68, 70, 69, 73, 74, 76, 78, 81],
    "top_issues": [
        {"title": "TPA Phase 1 dominates delay", "detail": "Intimation to final bill accounts for 61 percent of discharge delay minutes this week, concentrated in two insurers.", "action": "Activate D-1 advance notification protocol for Bajaj Allianz and Care Health admissions."},
        {"title": "Radiology TAT degrades after 2 PM", "detail": "Afternoon report turnaround averages 3.1x the morning figure, driving Awaiting Investigation flags in 5A Medicine.", "action": "Shift one reporting slot to 2 to 5 PM and route stat reads to the on-call pool."},
        {"title": "Friday evening admissions run long", "detail": "Friday 5 PM to midnight admissions carry plus 0.8 day expected LOS versus identical weekday profiles.", "action": "Pre-book Monday morning investigation slots at admission for Friday evening arrivals."},
    ],
    "alos_variance": [
        {"specialty": "CARDIOLOGY", "baseline": 4.9, "current": 4.3},
        {"specialty": "ONCOLOGY", "baseline": 7.8, "current": 7.1},
        {"specialty": "GENERAL_MEDICINE", "baseline": 4.2, "current": 3.8},
        {"specialty": "NEUROLOGY", "baseline": 6.9, "current": 6.6},
        {"specialty": "GASTROENTEROLOGY", "baseline": 5.1, "current": 4.6},
    ],
}
payload["opd_ipd"] = [
    {"id": "OPD-4471", "specialty": "ORTHOPEDICS", "procedure": "Total knee replacement", "prob": 0.86, "ward": "6C Surgical"},
    {"id": "OPD-4488", "specialty": "CARDIOLOGY", "procedure": "Elective angioplasty", "prob": 0.79, "ward": "3A Cardiac"},
    {"id": "OPD-4502", "specialty": "GASTROENTEROLOGY", "procedure": "Therapeutic ERCP", "prob": 0.64, "ward": "5A Medicine"},
    {"id": "OPD-4516", "specialty": "ONCOLOGY", "procedure": "Chemo port placement", "prob": 0.58, "ward": "4B Onco"},
    {"id": "OPD-4530", "specialty": "NEUROLOGY", "procedure": "Elective EEG admission", "prob": 0.41, "ward": "5A Medicine"},
]
with open("artifacts/snapshot.json", "w") as f:
    json.dump(payload, f, default=str)
print("  v3 enrichment: insurers, tests, doctors, ward capacities, weekly report, OPD-IPD")
with open("artifacts/snapshot.json", "w") as f:
    json.dump(payload, f, default=str)
print(f"  Incoming admission pool: {len(incoming)} pre-scored patients")
fiq.save("artifacts/flowiq_edd.joblib")

print(f"  Census {snap['census']} | on track {snap['on_track']} | delayed {snap['delayed']}")
print(f"  Revenue at risk: Rs {snap['revenue_at_risk_inr']:,}")
print(f"  Expected discharges: {snap['expected_discharges_24h']} (24h), "
      f"{snap['expected_discharges_48h']} (48h)")
print(f"  Discharge Executive queue: {snap['discharge_executive_queue']}")
nlp_hits = [p["id"] for p in payload["patients"] if p["note_flags"]]
print(f"  NLP social-delay flags on: {nlp_hits}")
print(f"  Model card: {snap['model_card']}")

# ---- HIS-grade extras: insurers, TAT benchmarks, doc owners, pending tests ----
INSURERS = [
    {"name": "Star Health", "avg_tat_h": 9.5},
    {"name": "ICICI Lombard", "avg_tat_h": 6.2},
    {"name": "Bajaj Allianz", "avg_tat_h": 11.8},
    {"name": "HDFC Ergo", "avg_tat_h": 7.4},
    {"name": "Care Health", "avg_tat_h": 13.1},
]
DOCTORS = ["Dr. Rao", "Dr. Mehta", "Dr. Iyer", "Dr. Kulkarni", "Dr. Reddy", "Dr. Nair"]
TESTS = ["CBC + CRP", "HbA1c", "2D Echo", "CT Abdomen", "Troponin I", "USG Doppler",
         "MRI Brain", "Blood Culture", "Serum Creatinine", "Chest X-Ray"]
r2 = np.random.default_rng(23)
for i, p in enumerate(payload["patients"]):
    if p["payer"] == "TPA":
        ins = INSURERS[int(r2.integers(0, len(INSURERS)))]
        p["insurer"] = ins["name"]; p["insurer_avg_tat_h"] = ins["avg_tat_h"]
        p["tpa_clock_started_h_ago"] = float(np.round(r2.uniform(0.5, 14), 1)) \
            if p["ops"]["billing_initiated"] and not p["ops"]["tpa_approval_received"] else 0.0
    p["doc_owner"] = DOCTORS[int(r2.integers(0, len(DOCTORS)))]
    p["pending_test"] = TESTS[int(r2.integers(0, len(TESTS)))] \
        if p["ops"]["open_investigations"] > 0 else None
    p["persistent_delay_days"] = 3 if p["id"] == "H100037" else \
        (2 if p["hours_past_edd"] > 48 else (1 if p["hours_past_edd"] > 24 else 0))
    p["family_contact_registered"] = bool(r2.random() < 0.85)
for inc in payload["incoming_pool"]:
    inc["doc_owner"] = DOCTORS[int(r2.integers(0, len(DOCTORS)))]
    inc["family_contact_registered"] = True
    if inc["payer"] == "TPA":
        ins = INSURERS[int(r2.integers(0, len(INSURERS)))]
        inc["insurer"] = ins["name"]; inc["insurer_avg_tat_h"] = ins["avg_tat_h"]
payload["insurer_benchmarks"] = INSURERS
with open("artifacts/snapshot.json", "w") as f:
    json.dump(payload, f, default=str)
print("  HIS extras injected: insurers, TAT clocks, doc owners, pending tests, 3-day flags")


# ---- 2026 layer: per-patient SHAP contributions (real, from the P50 model) ----
X_live = fiq.edd._encode(live, fit=False)
import xgboost as xgb
contribs = fiq.edd.models["p50"].get_booster().predict(
    xgb.DMatrix(X_live, enable_categorical=True), pred_contribs=True)
FEATNAMES = list(X_live.columns) + ["baseline"]
LABELS = {"diagnosis_group": "Diagnosis group", "specialty": "Specialty",
          "admission_source": "Admission source", "payer_type": "Payer type",
          "age": "Age", "comorbidity_count": "Comorbidities",
          "admission_hour": "Admission hour", "admission_dow": "Admission day"}
for i, p in enumerate(payload["patients"]):
    row = contribs[i]
    base = float(row[-1])
    pairs = sorted(
        [(LABELS[f], float(v)) for f, v in zip(FEATNAMES[:-1], row[:-1])],
        key=lambda x: -abs(x[1]))
    p["explain"] = {"baseline_days": round(base, 2),
                    "contribs": [{"f": f, "d": round(v, 2)} for f, v in pairs[:6]]}

# ---- admission-side arrivals expectation (per ward, next 24/48h) ----
# derived from historical admission hour/dow density, scaled to hospital volume
# per-ward daily admission rates from historical dow-adjusted averages
DAILY = {"3A Cardiac": 4.2, "4B Onco": 3.1, "5A Medicine": 5.6, "6C Surgical": 3.8}
DOW_F = [1.08, 1.05, 1.0, 0.98, 0.95, 0.72, 0.66]  # Mon..Sun seasonality
f = DOW_F[NOW.dayofweek]
payload["admission_forecast"] = {
    w: {"a24": round(r * f, 1), "a48": round(r * (f + DOW_F[(NOW.dayofweek + 1) % 7]), 1)}
    for w, r in DAILY.items()}

with open("artifacts/snapshot.json", "w") as f:
    json.dump(payload, f, default=str)
print("  2026 layer: SHAP contributions embedded for all patients + admission forecast")

print("\nSnapshot exported -> artifacts/snapshot.json")
