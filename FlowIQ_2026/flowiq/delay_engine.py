"""Continuous delay detection engine.

Event-driven, not batch: call evaluate() every time an HMS event fires
(lab result filed, procedure completed, billing stage updated, discharge
summary saved). For every patient past their EDD it checks the four
auto-detectable delay reasons and assigns the escalation level from hours
past the P90 upper bound. Anything it cannot classify goes to the
Discharge Executive queue — by design the 5-8 genuinely unresolvable
cases per day, not every case.
"""
from __future__ import annotations
import pandas as pd
from .config import INVESTIGATION_STALE_HOURS, ESCALATION_LADDER


def _escalation(hours_past_p90: float) -> str | None:
    if hours_past_p90 < 0:
        return None
    level = ESCALATION_LADDER[0][1]
    for threshold, name in ESCALATION_LADDER:
        if hours_past_p90 >= threshold:
            level = name
    return level


def evaluate(live: pd.DataFrame, now: pd.Timestamp) -> pd.DataFrame:
    """live must carry EDD columns from EDDModel.predict plus operational
    state columns:
      open_investigations (int), oldest_pending_result_hours (float),
      billing_initiated (0/1), tpa_approval_received (0/1),
      discharge_decided (0/1), summary_completed (0/1), docs_completed (0/1),
      procedure_scheduled (0/1), procedure_completed (0/1)
    """
    out = live.copy()
    now = pd.Timestamp(now)
    out["hours_past_edd"] = ((now - pd.to_datetime(out["edd_p50"]))
                             .dt.total_seconds() / 3600).round(1)
    out["hours_past_p90"] = ((now - pd.to_datetime(out["edd_p90"]))
                             .dt.total_seconds() / 3600).round(1)

    reasons, escalations = [], []
    for _, r in out.iterrows():
        flags = []
        if r["hours_past_edd"] > 0:
            if (r.get("open_investigations", 0) > 0 and
                    r.get("oldest_pending_result_hours", 0) > INVESTIGATION_STALE_HOURS):
                flags.append("AWAITING_INVESTIGATION")
            if r.get("billing_initiated", 0) == 1 and r.get("tpa_approval_received", 0) == 0 \
                    and str(r.get("payer_type", "")) == "TPA":
                flags.append("TPA_APPROVAL_PENDING")
            if r.get("discharge_decided", 0) == 1 and \
                    (r.get("summary_completed", 0) == 0 or r.get("docs_completed", 0) == 0):
                flags.append("INCOMPLETE_DOCUMENTATION")
            if r.get("procedure_scheduled", 0) == 1 and r.get("procedure_completed", 0) == 0:
                flags.append("PROCEDURE_NOT_COMPLETED")
            if not flags:
                flags.append("UNCLASSIFIED_TO_DISCHARGE_EXECUTIVE")
        reasons.append("|".join(flags) if flags else "ON_TRACK")
        escalations.append(_escalation(r["hours_past_p90"]) or "NONE")

    out["delay_reasons"] = reasons
    out["escalation_level"] = escalations
    return out
