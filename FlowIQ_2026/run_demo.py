"""FlowIQ end-to-end demonstration. Run: python run_demo.py"""
import numpy as np
import pandas as pd
from flowiq.data_generator import generate_history, generate_live_census
from flowiq.pipeline import FlowIQ

pd.set_option("display.width", 160)
NOW = pd.Timestamp.now().floor("min")   # real time — the board is "as of now"

# ------------------------------------------------- 1. Train on history
print("=" * 70)
print("STEP 1  Training EDD engine on 8,000 historical discharges")
history = generate_history(8000)
fiq = FlowIQ().train(history)
print("  Model quality:", fiq.edd.metrics)
print("  Top drivers of LOS:")
print(fiq.edd.feature_importance().head(5).round(3).to_string())
fiq.save("artifacts/flowiq_edd.joblib")
print("  Saved -> artifacts/flowiq_edd.joblib")

# ------------------------------------------------- 2. Admission profiling
print("\n" + "=" * 70)
print("STEP 2  Two admissions at this moment — EDD with confidence band")
new = pd.DataFrame([
    dict(patient_id="H900001", ward="W3", diagnosis_group="ARRHYTHMIA",
         specialty="CARDIOLOGY", admission_source="WARD", payer_type="CASH",
         age=35, comorbidity_count=0, admission_hour=NOW.hour,
         admission_dow=NOW.dayofweek, admission_ts=NOW - pd.Timedelta("50min")),
    dict(patient_id="H900002", ward="W7", diagnosis_group="ONCO_SURGICAL",
         specialty="ONCOLOGY", admission_source="ICU", payer_type="TPA",
         age=67, comorbidity_count=3, admission_hour=NOW.hour,
         admission_dow=NOW.dayofweek, admission_ts=NOW - pd.Timedelta("20min")),
])
adm = fiq.admit(new)
print(adm[["patient_id", "specialty", "payer_type",
           "los_p10", "los_p50", "los_p90", "edd_p50"]].to_string(index=False))
print("  Note the band: simple cardiac case narrow, complex oncology wide.")

# ------------------------------------------------- 3. Survival curve
print("\n" + "=" * 70)
print("STEP 3  Kaplan-Meier discharge probability, ONCOLOGY + TPA cohort")
curve = fiq.discharge_curve("ONCOLOGY", "TPA", horizon=10)
print(f"  Cohort: {curve['cohort']}  (n={curve['n']}, median LOS {curve['median_los']}d)")
for d, p in curve["prob_discharged_by_day"].items():
    print(f"    day {d:>2}: {p*100:5.1f}% discharged   " + "#" * int(p * 40))

# ------------------------------------------------- 4. Live ward snapshot
print("\n" + "=" * 70)
print("STEP 4  Live ward intelligence board (30-patient census, as of now)")
# seed=None -> a fresh, different census every run, like a live HMS feed
live = generate_live_census(30, now=NOW)

snap = fiq.ward_snapshot(live, NOW)
print(f"  As of {snap['as_of']} | census {snap['census']} | "
      f"on track {snap['on_track']} | delayed {snap['delayed']}")
print(f"  Expected discharges: {snap['expected_discharges_24h']} in 24h, "
      f"{snap['expected_discharges_48h']} in 48h")
print(f"  Discharge Executive queue (unclassified only): "
      f"{snap['discharge_executive_queue']}")
print("\n  Expected bed releases by ward:")
print(snap["beds_by_ward"].to_string())
print("\n  Board (top 12 by readiness):")
print(snap["board"].head(12).to_string(index=False))

print("\nDemo complete. To run on real MedMantra data, load your extract with")
print("the columns in flowiq/config.py and call FlowIQ().train(your_df).")
