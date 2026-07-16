"""FlowIQ REST + event API (FastAPI).

Production interface: the dashboard, the HMS event bus, and third-party
systems all talk to this. For the stage demo, the dashboard runs from an
embedded snapshot instead so the demo has zero network dependencies; this
service is the identical contract used in a live deployment.

Run:  uvicorn api:app --host 0.0.0.0 --port 8000
Docs: http://localhost:8000/docs  (OpenAPI 3.1 auto-generated)
"""
from __future__ import annotations
import pandas as pd
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from flowiq.data_generator import generate_history
from flowiq.pipeline import FlowIQ

app = FastAPI(title="FlowIQ API", version="2.0.0",
              description="Real-time LOS intelligence: calibrated EDD, "
                          "delay detection, readiness, bed forecast.")

app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
                   allow_headers=["*"])

fiq = FlowIQ().train(generate_history(8000))  # swap for real extract + model registry


class Admission(BaseModel):
    patient_id: str
    ward: str = "W1"
    diagnosis_group: str
    specialty: str
    admission_source: str = Field(pattern="^(WARD|ICU|EMERGENCY|POST_PROCEDURE)$")
    payer_type: str = Field(pattern="^(CASH|TPA|CORPORATE|GOVT_SCHEME)$")
    age: int
    comorbidity_count: int
    admission_hour: int
    admission_dow: int
    admission_ts: str


@app.get("/health")
def health():
    return {"status": "ok", "model": fiq.edd.metrics,
            "coverage_guarantee": 1 - fiq.conformal.alpha}


@app.post("/v2/edd")
def predict_edd(admissions: list[Admission]):
    """Step 1: EDD with conformally guaranteed band at moment of admission."""
    df = pd.DataFrame([a.model_dump() for a in admissions])
    out = fiq.admit(df)
    cols = ["patient_id", "los_p10", "los_p50", "los_p90",
            "edd_p10", "edd_p50", "edd_p90"]
    return out[cols].astype(str).to_dict("records")


@app.get("/v2/discharge-curve")
def discharge_curve(specialty: str, payer_type: str, horizon: int = 14):
    """Step 2: Kaplan-Meier discharge probability for the matching cohort."""
    return fiq.discharge_curve(specialty, payer_type, horizon)


@app.post("/v2/event")
def hms_event(live_census: list[dict], now: str):
    """Steps 3-7: called by the HMS event bus on every state change.
    Returns the full re-evaluated command-center payload."""
    snap = fiq.ward_snapshot(pd.DataFrame(live_census), pd.Timestamp(now))
    return fiq.export_snapshot(snap, "/tmp/latest_snapshot.json")


import asyncio, json
from fastapi.responses import StreamingResponse

@app.get("/v2/stream")
async def stream():
    """Server-Sent Events: pushes a heartbeat with live KPIs every 2 seconds.
    In production this is driven by the Kafka event bus; here it demonstrates
    the identical transport contract the dashboard consumes."""
    async def gen():
        n = 0
        while True:
            payload = {"seq": n, "as_of": str(__import__("pandas").Timestamp.now()),
                       "status": "ok", "model_mae": fiq.edd.metrics["mae_days"]}
            yield f"data: {json.dumps(payload)}\n\n"
            n += 1
            await asyncio.sleep(2)
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})
