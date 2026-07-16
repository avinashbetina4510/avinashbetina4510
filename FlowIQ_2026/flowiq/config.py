"""FlowIQ configuration. Single source of truth for schema and constants.

To run on real MedMantra extracts, map your HMS columns to ADMISSION_SCHEMA
and EVENT_SCHEMA below. Nothing else in the codebase needs to change.
"""

# ---- The seven admission variables read at the moment of admission ----
CATEGORICAL_FEATURES = [
    "diagnosis_group",     # ICD-10 chapter / service-line grouping
    "specialty",           # admitting specialty
    "admission_source",    # WARD / ICU / EMERGENCY / POST_PROCEDURE
    "payer_type",          # CASH / TPA / CORPORATE / GOVT_SCHEME
]
NUMERIC_FEATURES = [
    "age",
    "comorbidity_count",   # number of active comorbidities
    "admission_hour",      # 0-23, captures Friday-evening effect with dow
    "admission_dow",       # 0=Mon ... 6=Sun
]
ALL_FEATURES = CATEGORICAL_FEATURES + NUMERIC_FEATURES

TARGET = "los_days"        # observed length of stay in days (training only)

# ---- Quantiles for the EDD confidence band ----
QUANTILES = {"p10": 0.10, "p50": 0.50, "p90": 0.90}

# ---- Auto-detectable delay reasons (event-driven engine) ----
DELAY_REASONS = {
    "AWAITING_INVESTIGATION": "Open investigation order, no result filed > 4 hrs",
    "TPA_APPROVAL_PENDING":   "Discharge billing initiated, TPA approval not received",
    "INCOMPLETE_DOCUMENTATION": "Discharge decided, summary/documents not completed",
    "PROCEDURE_NOT_COMPLETED": "Scheduled procedure not yet performed",
}

INVESTIGATION_STALE_HOURS = 4.0

# ---- Discharge Readiness Score weights (updated 4x daily) ----
READINESS_WEIGHTS = {
    "los_vs_edd":            0.35,  # how far along the predicted stay the patient is
    "investigation_complete": 0.25,
    "procedure_complete":     0.20,
    "documentation_complete": 0.10,
    "billing_clear":          0.10,
}

# ---- Escalation thresholds (hours past EDD upper bound) ----
ESCALATION_LADDER = [
    (0,  "L1_WARD_COORDINATOR"),
    (12, "L2_DUTY_MEDICAL_OFFICER"),
    (24, "L3_DISCHARGE_EXECUTIVE"),
    (48, "L4_OPERATIONS_HEAD"),
]

RANDOM_STATE = 42
