"""Synthetic discharge dataset shaped like a MedMantra extract — realistic mode.

This exists so FlowIQ trains and runs end-to-end with zero external data.
Replace with a real extract (same columns) and the entire pipeline works
unchanged.

Realism model (all effects are documented, tunable constants below):
  * case mix          — specialty volumes and diagnosis mix within specialty
                        follow typical Indian private tertiary-care shares
  * demographics      — age distribution differs per diagnosis (joint
                        replacements ~66y, trauma ~38y); comorbidity count
                        rises with age (Poisson with age-dependent rate)
  * payer mix         — working-age patients skew CORPORATE/TPA, older
                        patients skew CASH/GOVT_SCHEME
  * admission timing  — electives arrive weekday mornings, emergencies
                        around the clock with an evening peak, almost no
                        elective admissions on Sundays
  * LOS structure     — specialty baseline + diagnosis adjustment + payer
                        friction (TPA adds discharge-side delay) + ICU/ED
                        source + age + comorbidity load + Friday-evening
                        effect + seasonal effect (monsoon fevers, winter
                        COPD), with diagnosis-specific spread (chemo cycles
                        tightly scheduled, palliative stays highly variable)
  * discharge timing  — discharges snap to the real-world 10:00-14:00
                        window; Sunday discharges get pushed to Monday
                        about half the time
  * live census       — length-biased (long-stay patients are
                        over-represented in a point-in-time census, exactly
                        as in a real ward) and operational flags are
                        consistent with each patient's progress through
                        their stay: billing starts near the end, TPA
                        approval can only be pending for TPA patients,
                        procedures complete as the stay advances.

By default `generate_history` timestamps episodes over the ~18 months up to
the moment you run it, and `generate_live_census` anchors to the current
wall clock — so every run looks like a live hospital feed, not a frozen demo.
"""
import numpy as np
import pandas as pd
from .config import RANDOM_STATE

# ---------------------------------------------------------------- case mix
SPECIALTY_MIX = {
    "GENERAL_MEDICINE": 0.22, "CARDIOLOGY": 0.17, "ORTHOPEDICS": 0.14,
    "GASTROENTEROLOGY": 0.13, "ONCOLOGY": 0.13, "NEUROLOGY": 0.11,
    "NEPHROLOGY": 0.10,
}
DIAG_MIX = {  # diagnosis shares within each specialty
    "CARDIOLOGY":       [("ACS", .42), ("HEART_FAILURE", .35), ("ARRHYTHMIA", .23)],
    "ONCOLOGY":         [("CHEMO_CYCLE", .48), ("ONCO_SURGICAL", .38), ("PALLIATIVE", .14)],
    "ORTHOPEDICS":      [("JOINT_REPLACEMENT", .38), ("TRAUMA_FRACTURE", .40), ("SPINE", .22)],
    "GENERAL_MEDICINE": [("FEBRILE_ILLNESS", .44), ("DIABETES_COMPLICATION", .32), ("COPD_EXAC", .24)],
    "GASTROENTEROLOGY": [("GI_BLEED", .30), ("PANCREATITIS", .34), ("LIVER_DISEASE", .36)],
    "NEUROLOGY":        [("STROKE", .48), ("SEIZURE", .30), ("NEURO_INFECTION", .22)],
    "NEPHROLOGY":       [("AKI", .40), ("CKD_ADMISSION", .35), ("DIALYSIS_ACCESS", .25)],
}
SPECIALTY_BASE_LOS = {
    "CARDIOLOGY": 4.2, "ONCOLOGY": 6.5, "ORTHOPEDICS": 4.8,
    "GENERAL_MEDICINE": 3.6, "GASTROENTEROLOGY": 4.5,
    "NEUROLOGY": 6.0, "NEPHROLOGY": 5.2,
}
DIAG_ADJ = {
    "ACS": 0.6, "HEART_FAILURE": 1.4, "ARRHYTHMIA": -0.8,
    "CHEMO_CYCLE": -2.0, "ONCO_SURGICAL": 1.8, "PALLIATIVE": 2.5,
    "JOINT_REPLACEMENT": -0.5, "TRAUMA_FRACTURE": 1.2, "SPINE": 0.8,
    "FEBRILE_ILLNESS": -0.6, "DIABETES_COMPLICATION": 0.9, "COPD_EXAC": 0.7,
    "GI_BLEED": 0.4, "PANCREATITIS": 1.6, "LIVER_DISEASE": 1.2,
    "STROKE": 1.5, "SEIZURE": -1.2, "NEURO_INFECTION": 2.0,
    "AKI": 0.8, "CKD_ADMISSION": 0.3, "DIALYSIS_ACCESS": -1.5,
}
# diagnosis-specific spread of the lognormal noise: scheduled care is
# predictable, palliative / stroke recovery is not
DIAG_SIGMA = {
    "CHEMO_CYCLE": 0.12, "JOINT_REPLACEMENT": 0.16, "DIALYSIS_ACCESS": 0.18,
    "ARRHYTHMIA": 0.22, "SEIZURE": 0.24,
    "PALLIATIVE": 0.50, "STROKE": 0.40, "ONCO_SURGICAL": 0.35,
    "LIVER_DISEASE": 0.34, "NEURO_INFECTION": 0.34,
}
DEFAULT_SIGMA = 0.28

# age profile per diagnosis (mean, sd); fallback per specialty
DIAG_AGE = {
    "JOINT_REPLACEMENT": (66, 8), "TRAUMA_FRACTURE": (38, 16), "SPINE": (48, 13),
    "ACS": (58, 11), "HEART_FAILURE": (66, 11), "ARRHYTHMIA": (52, 16),
    "CHEMO_CYCLE": (55, 13), "ONCO_SURGICAL": (58, 12), "PALLIATIVE": (64, 12),
    "STROKE": (63, 12), "SEIZURE": (36, 15), "NEURO_INFECTION": (44, 18),
    "COPD_EXAC": (64, 10), "FEBRILE_ILLNESS": (42, 19),
    "DIABETES_COMPLICATION": (57, 12),
    "GI_BLEED": (54, 15), "PANCREATITIS": (42, 13), "LIVER_DISEASE": (50, 12),
    "AKI": (56, 16), "CKD_ADMISSION": (58, 13), "DIALYSIS_ACCESS": (54, 14),
}
PAYER_ADJ = {"CASH": 0.0, "TPA": 0.9, "CORPORATE": 0.5, "GOVT_SCHEME": 1.2}
SOURCE_ADJ = {"WARD": 0.0, "EMERGENCY": 0.7, "ICU": 2.2, "POST_PROCEDURE": 0.4}
# admission source mix per specialty (WARD, EMERGENCY, ICU, POST_PROCEDURE)
SOURCE_MIX = {
    "CARDIOLOGY":       [.25, .38, .17, .20],
    "ONCOLOGY":         [.55, .12, .08, .25],
    "ORTHOPEDICS":      [.45, .25, .04, .26],
    "GENERAL_MEDICINE": [.28, .55, .12, .05],
    "GASTROENTEROLOGY": [.30, .40, .10, .20],
    "NEUROLOGY":        [.25, .48, .17, .10],
    "NEPHROLOGY":       [.42, .30, .10, .18],
}
SOURCES = ["WARD", "EMERGENCY", "ICU", "POST_PROCEDURE"]
PAYERS = ["CASH", "TPA", "CORPORATE", "GOVT_SCHEME"]
# elective admissions concentrate Mon-Thu; Sunday electives are rare
ELECTIVE_DOW_P = np.array([.21, .20, .19, .18, .13, .07, .02])
EMERGENCY_DOW_P = np.array([.145, .14, .14, .14, .15, .145, .14])

# diagnoses that essentially always involve a procedure while admitted
PROCEDURAL_DIAGS = {
    "ONCO_SURGICAL", "JOINT_REPLACEMENT", "SPINE", "TRAUMA_FRACTURE",
    "DIALYSIS_ACCESS", "GI_BLEED", "ACS",
}
SOCIAL_NOTES = [
    "Patient stable. Family not ready for discharge, awaiting son from Vizag.",
    "Vitals normal. Ambulance not arranged for tomorrow morning.",
    "Comfortable overnight. Financial counseling requested re estimate concern.",
    "Mobilizing well. Rehab bed awaited at step-down facility.",
    "Attendant unavailable today; discharge teaching deferred.",
    "Stable. Awaiting home oxygen concentrator delivery before discharge.",
]


# ---------------------------------------------------------------- sampling
def _sample_payer(age, rng):
    """Payer mix shifts with age: working age skews CORPORATE/TPA."""
    p = np.empty((len(age), 4))
    working = (age >= 25) & (age <= 60)
    p[working] = [0.24, 0.46, 0.24, 0.06]
    p[~working] = [0.38, 0.34, 0.06, 0.22]
    return np.array([rng.choice(PAYERS, p=row) for row in p])


def _sample_admission_hour(source, rng):
    """Electives arrive in the morning; emergencies 24h with evening peak."""
    n = len(source)
    hour = np.empty(n, dtype=int)
    elective = np.isin(source, ["WARD", "POST_PROCEDURE"])
    hour[elective] = np.clip(
        rng.normal(9.5, 2.2, elective.sum()), 6, 18).astype(int)
    emerg = ~elective
    ne = emerg.sum()
    evening_peak = rng.random(ne) < 0.45
    h = np.where(evening_peak,
                 np.clip(rng.normal(20, 2.5, ne), 0, 23),
                 rng.uniform(0, 24, ne))
    hour[emerg] = h.astype(int) % 24
    return hour


def _sample_admissions(n, rng, end):
    """Draw n admissions with realistic joint distributions, timestamped
    over the ~18 months ending at `end`."""
    specialties = rng.choice(list(SPECIALTY_MIX), size=n,
                             p=list(SPECIALTY_MIX.values()))
    diagnosis = np.array([
        rng.choice([d for d, _ in DIAG_MIX[s]], p=[p for _, p in DIAG_MIX[s]])
        for s in specialties])
    mean_sd = np.array([DIAG_AGE[d] for d in diagnosis])
    age = np.clip(rng.normal(mean_sd[:, 0], mean_sd[:, 1]), 18, 92).round(0)
    comorb = rng.poisson(np.clip(0.15 + 0.05 * (age - 30), 0.1, 4.5)).clip(0, 7)
    payer = _sample_payer(age, rng)
    source = np.array([rng.choice(SOURCES, p=SOURCE_MIX[s]) for s in specialties])
    hour = _sample_admission_hour(source, rng)
    elective = np.isin(source, ["WARD", "POST_PROCEDURE"])
    dow = np.where(elective,
                   rng.choice(7, size=n, p=ELECTIVE_DOW_P),
                   rng.choice(7, size=n, p=EMERGENCY_DOW_P))

    # timestamp: random day in the window, shifted back to the sampled
    # weekday, with the sampled hour and a random minute
    end = pd.Timestamp(end)
    days_back = rng.uniform(3, 540, n)
    ts = end.normalize() - pd.to_timedelta(days_back, unit="D")
    shift = (ts.dayofweek - dow) % 7
    ts = ts - pd.to_timedelta(shift, unit="D")
    ts = ts + pd.to_timedelta(hour, unit="h") \
            + pd.to_timedelta(rng.integers(0, 60, n), unit="m")

    return pd.DataFrame({
        "diagnosis_group": diagnosis,
        "specialty": specialties,
        "admission_source": source,
        "payer_type": payer,
        "age": age,
        "comorbidity_count": comorb,
        "admission_hour": hour,
        "admission_dow": dow,
        "admission_ts": ts,
    })


def _true_los(adm, rng):
    """Length of stay with clinical, operational, temporal and seasonal
    structure, plus realistic discharge-time-of-day behavior."""
    mu = (
        np.array([SPECIALTY_BASE_LOS[s] for s in adm["specialty"]])
        + np.array([DIAG_ADJ[d] for d in adm["diagnosis_group"]])
        + np.array([PAYER_ADJ[p] for p in adm["payer_type"]])
        + np.array([SOURCE_ADJ[s] for s in adm["admission_source"]])
        + 0.030 * (adm["age"].values - 50)
        + 0.55 * adm["comorbidity_count"].values
        + np.where((adm["admission_dow"].values == 4)
                   & (adm["admission_hour"].values >= 17), 0.8, 0.0)
        + np.where(adm["admission_hour"].values >= 20, 0.3, 0.0)
    )
    # seasonality: monsoon fevers/infections, winter respiratory load
    month = pd.DatetimeIndex(adm["admission_ts"]).month.values
    monsoon = np.isin(month, [7, 8, 9]) & np.isin(
        adm["diagnosis_group"], ["FEBRILE_ILLNESS", "NEURO_INFECTION"])
    winter = np.isin(month, [12, 1, 2]) & np.isin(
        adm["diagnosis_group"], ["COPD_EXAC", "HEART_FAILURE"])
    mu = mu + 0.4 * monsoon + 0.3 * winter

    sigma = np.array([DIAG_SIGMA.get(d, DEFAULT_SIGMA)
                      for d in adm["diagnosis_group"]])
    los = np.clip(mu * rng.lognormal(0, sigma), 1.0, 45.0)

    # discharge time of day: hospitals discharge late morning / early
    # afternoon, and Sunday discharges often slip to Monday
    adm_ts = pd.DatetimeIndex(adm["admission_ts"])
    dis = adm_ts + pd.to_timedelta(los, unit="D")
    snap = rng.random(len(los)) < 0.75
    target_hour = np.clip(rng.normal(11.5, 1.8, len(los)), 8, 20)
    snapped = dis.normalize() + pd.to_timedelta(target_hour, unit="h")
    dis = pd.DatetimeIndex(np.where(snap, snapped, dis))
    sunday_push = (dis.dayofweek == 6) & (rng.random(len(los)) < 0.5)
    dis = dis + pd.to_timedelta(np.where(sunday_push, 1.0, 0.0), unit="D")
    los = np.asarray((dis - adm_ts).total_seconds()) / 86400.0
    return np.clip(los, 1.0, 45.0)


# ---------------------------------------------------------------- public API
def generate_history(n: int = 8000, seed: int = RANDOM_STATE,
                     end=None) -> pd.DataFrame:
    """Completed (discharged) episodes for training. Timestamped over the
    ~18 months ending at `end` (default: the moment you call it)."""
    rng = np.random.default_rng(seed)
    end = pd.Timestamp.now() if end is None else pd.Timestamp(end)
    adm = _sample_admissions(n, rng, end)
    adm.insert(0, "patient_id", [f"H{100000+i}" for i in range(n)])
    adm["los_days"] = _true_los(adm, rng).round(2)
    adm["discharged"] = 1  # historical records are complete (uncensored)
    return adm.drop(columns=["admission_ts"])


def generate_live_census(n: int = 30, now=None, seed=None,
                         ward_map=None) -> pd.DataFrame:
    """Point-in-time ward census anchored to the real clock.

    Length-biased: long-stay patients are over-represented, as in any real
    census. Operational flags are consistent with each patient's progress
    through their predicted stay. Pass seed=None (default) for a different
    census every run — like a live HMS feed.
    """
    rng = np.random.default_rng(seed)
    now = pd.Timestamp.now().floor("min") if now is None else pd.Timestamp(now)
    ward_map = ward_map or {
        "CARDIOLOGY": "3A Cardiac", "ONCOLOGY": "4B Onco",
        "ORTHOPEDICS": "6C Surgical", "GASTROENTEROLOGY": "6C Surgical",
    }  # everything else lands in 5A Medicine

    # oversample, then draw the census length-biased (P ~ LOS)
    pool = _sample_admissions(4 * n, rng, now)
    pool_los = _true_los(pool, rng)
    pick = rng.choice(len(pool), size=n, replace=False,
                      p=pool_los / pool_los.sum())
    adm = pool.iloc[pick].reset_index(drop=True)
    true_los = pool_los[pick]

    # where is each patient in their stay? ~18% are already past their
    # expected discharge (the delayed cases the platform exists to catch)
    overdue = rng.random(n) < 0.18
    frac = np.where(overdue, rng.uniform(1.02, 1.45, n),
                    rng.uniform(0.08, 0.98, n))
    days_in = np.maximum(frac * true_los, 0.05)
    adm["admission_ts"] = now - pd.to_timedelta(days_in, unit="D")
    progress = np.clip(days_in / true_los, 0, 1.5)

    adm.insert(0, "patient_id", [f"H{100000+i}" for i in range(n)])
    adm["ward"] = [ward_map.get(s, "5A Medicine") for s in adm["specialty"]]

    # ---- operational state, consistent with stay progress ----
    total_inv = (2 + rng.poisson(0.8 * true_los)).clip(2, 14)
    # investigations close out as the stay advances; overdue patients who
    # are "awaiting investigation" keep one or two stubbornly open
    open_inv = rng.binomial(total_inv,
                            np.clip(0.45 * (1.1 - progress), 0.02, 0.6))
    stuck = overdue & (rng.random(n) < 0.45)
    open_inv = np.where(stuck, np.maximum(open_inv, 1), open_inv)
    pending_h = np.where(
        open_inv > 0,
        np.where(stuck, rng.uniform(4.5, 16, n), rng.lognormal(0.8, 0.8, n)),
        0.0).round(1)

    near_end = progress > 0.8
    billing = (near_end & (rng.random(n) < 0.85)) | (rng.random(n) < 0.05)
    is_tpa = (adm["payer_type"] == "TPA").values
    tpa_ok = billing & (~is_tpa | (rng.random(n) < 0.55))
    decided = (progress > 0.85) & (rng.random(n) < 0.8)
    summary = decided & (rng.random(n) < 0.7)
    docs = decided & (rng.random(n) < 0.65)
    procedural = adm["diagnosis_group"].isin(PROCEDURAL_DIAGS).values
    proc_sched = procedural | (rng.random(n) < 0.25)
    proc_done = proc_sched & ((progress > rng.uniform(0.15, 0.55, n))
                              | (rng.random(n) < 0.1))

    adm["total_investigations"] = total_inv
    adm["open_investigations"] = open_inv
    adm["oldest_pending_result_hours"] = pending_h
    adm["billing_initiated"] = billing.astype(int)
    adm["tpa_approval_received"] = tpa_ok.astype(int)
    adm["discharge_decided"] = decided.astype(int)
    adm["summary_completed"] = summary.astype(int)
    adm["docs_completed"] = docs.astype(int)
    adm["procedure_scheduled"] = proc_sched.astype(int)
    adm["procedure_completed"] = proc_done.astype(int)

    notes = np.array([""] * n, dtype=object)
    social = np.where(rng.random(n) < 0.15)[0]
    for i in social:
        notes[i] = SOCIAL_NOTES[int(rng.integers(0, len(SOCIAL_NOTES)))]
    adm["nursing_notes"] = notes
    return adm
