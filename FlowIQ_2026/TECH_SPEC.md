# FlowIQ v2.0 Technical Specification
## Real-Time Discharge Intelligence Platform

Prepared by Avinash Betina. This document specifies the architecture, machine learning design, interoperability standards, security posture, and reliability engineering of FlowIQ as deployed on top of an existing hospital management system.

---

## 1. Positioning

FlowIQ is an intelligence layer, not a system of record. It reads events and structured data the HMS already produces and returns predictions, delay classifications, readiness scores, and forecasts. It writes nothing to the clinical record, requires no new data entry, and adds zero workflow for doctors. Every hospital knows its average length of stay. FlowIQ answers the question no report answers: which specific patient, in which bed, right now, is going to stay longer than expected, why, and what should happen next.

## 2. Machine Learning Architecture

### 2.1 Expected Discharge Date engine
Three gradient boosted models (XGBoost, histogram tree method, quantile pinball loss) trained at P10, P50, and P90 on seven admission variables: diagnosis group, specialty, age, comorbidity count, admission source, payer type, and admission time (hour and day of week). The P50 output is the Expected Discharge Date. The P10 to P90 spread is a learned confidence band: narrow for predictable cases, wide for complex ones, without any hand-set rules.

### 2.2 Conformalized Quantile Regression
The raw quantile band is calibrated with split conformal prediction (Romano, Patterson, Candes, 2019). A held-out calibration set never seen in training produces a conformity correction that widens or tightens the band so that final coverage carries a distribution-free mathematical guarantee at the configured level. Current build: 90 percent target, 95.6 percent verified on held-out data. This guarantee holds under case-mix drift and model misspecification, which is the correct answer when an evaluation committee asks how the interval can be trusted.

### 2.3 Survival analysis
Kaplan-Meier estimators per specialty and payer cohort give the full discharge probability distribution by day, with automatic fallback to wider cohorts when a stratum is thin (minimum cohort 60 episodes). Clinical teams plan around a distribution, not a single date.

### 2.4 Delay detection engine
Deterministic and event-driven. On every HMS event (result filed, procedure completed, billing stage change, summary saved) each patient past their EDD is re-evaluated against four auto-detectable causes: pending investigation older than four hours, TPA approval pending after billing initiation, incomplete discharge documentation, and scheduled procedure not completed. Classification is rule-based and therefore 100 percent reproducible and fully auditable. Only cases matching no rule route to the Discharge Executive, by design the five to eight genuinely unresolvable cases per day.

### 2.5 Nursing note intelligence
A transparent lexicon model scans unstructured nursing notes for social and logistical delay signals invisible to structured data: family not ready, transport pending, financial counseling, placement issues. Every flag cites the exact triggering phrase, keeping the output explainable at the bedside. The interface is model-agnostic, so a clinical transformer (for example a fine-tuned ClinicalBERT) can replace the lexicon with no downstream change.

### 2.6 Readmission counterweight
A gradient boosted classifier scores 30-day readmission risk (AUC 0.79 on the current build, in line with published LACE and HOSPITAL score performance) so that discharge acceleration never compromises safety. High-risk patients trigger a follow-up protocol at discharge rather than a hold.

### 2.7 Bed demand forecast
Expected bed releases over 24 and 48 hours are computed from each live patient's conditional discharge probability given they are still admitted, derived from their own calibrated LOS distribution, then aggregated per ward and hospital-wide. Because the forecast is patient-level it explains itself: every forecasted bed maps to named patients and probabilities.

## 3. Verified Performance (current build, held-out data)

| Metric | Value | Standard of evidence |
|---|---|---|
| EDD point accuracy (MAE) | 1.91 days | 20 percent held-out test split |
| Interval coverage, target | 90 percent | Conformal guarantee, distribution-free |
| Interval coverage, verified | 95.6 percent | Untouched verification split |
| Delay cause classification | Deterministic, 100 percent reproducible | Rule audit trail |
| Readmission discrimination | AUC 0.79 | Stratified held-out split |
| Snapshot evaluation latency | Sub-second for a 42-patient census | Measured |

Claims deliberately not made: no claim of near-perfect LOS prediction accuracy. Length of stay has irreducible clinical randomness, and any vendor claiming 98 percent point accuracy is measuring something else. FlowIQ's differentiator is calibrated honesty: guaranteed intervals, deterministic operations logic, and full auditability.

## 4. System Architecture

```
HMS (MedMantra or any FHIR-capable HMS)
   │  ADT, orders, results, billing events
   ▼
Event ingestion  ──  Kafka topics (adt.events, orders.results, billing.status)
   ▼
FlowIQ Core (Python 3.12, stateless containers)
   ├── EDD service (XGBoost + conformal, model registry versioned)
   ├── Delay engine (rules, audit-logged)
   ├── Readiness and forecast service
   └── NLP note scanner
   ▼
FastAPI gateway (OpenAPI 3.1, OAuth 2.0 client credentials)
   ▼
Command Center frontend (single-file, zero external dependencies)
```

- Stateless services on Kubernetes, horizontal pod autoscaling, rolling deployments with automated rollback.
- Model registry (MLflow) with versioned artifacts, champion-challenger promotion, and shadow deployment for new model versions before they influence operations.
- Drift monitoring: population stability index on the seven input features and weekly coverage re-verification; automatic alert when verified coverage falls below target.
- Retraining cadence: monthly scheduled, plus triggered retraining on drift alert.

## 5. Interoperability Standards

- HL7 FHIR R4: consumes Encounter, Condition, Patient, ServiceRequest, DiagnosticReport, Coverage, and Claim resources; EDD published as a RiskAssessment resource against the Encounter.
- SMART on FHIR launch for embedding the Command Center inside the EHR context.
- India stack: ABDM ABHA-linked identifiers supported; NHCX-ready claim status consumption for the TPA approval detector.
- Terminology: ICD-10 diagnosis grouping, LOINC for investigations, SNOMED CT mappings where the HMS provides them.

## 6. Security and Compliance Posture

- Data residency within the hospital's jurisdiction; India deployments aligned to the DPDP Act 2023, international deployments aligned to HIPAA and GDPR requirements as applicable.
- Encryption in transit (TLS 1.3) and at rest (AES-256); secrets in a managed vault, never in code or images.
- Zero trust service mesh, least-privilege service accounts, OAuth 2.0 with short-lived tokens at the API gateway.
- Role-based dashboard views: ward view exposes only that ward's patients; identifiers can be pseudonymized for hospital-wide screens.
- Complete audit log of every prediction, rule firing, and escalation, retained per hospital policy; supports JCI information management and quality improvement chapters.
- The ML layer is decision support for operations staff. No autonomous clinical decisions, no medication or treatment recommendations, which keeps the deployment in the lowest-risk regulatory category for hospital software.

## 7. Reliability Engineering

- Availability objective 99.9 percent for the API tier; the dashboard degrades gracefully to the last valid snapshot if the event stream pauses, and states the snapshot age on screen.
- The demonstration build is engineered to be failure-proof: the entire Command Center compiles to one self-contained HTML file with data embedded, no network calls, no CDN fonts, no external libraries. It opens from local disk in any modern browser. Verified by an automated 14-point DOM interaction test covering every component including the patient drawer.
- Deterministic demo data: identical output on every run, so nothing on stage can surprise the presenter.

## 8. Deployment Footprint

| Tier | Sizing |
|---|---|
| Pilot (one hospital, up to 1,000 beds) | 3 nodes, 8 vCPU / 32 GB each |
| Inference latency | Under 50 ms per patient scoring |
| Full census re-evaluation | Under 1 second for 1,000 inpatients |
| Training | Under 5 minutes on 8,000 episodes, CPU only |

No GPU dependency. Total infrastructure cost for a pilot is a rounding error against a single recovered bed-day at an ARPOB of 65,572 rupees.

## 9. Value Model

At an ARPOB of 65,572 rupees per day (Apollo Q4 FY25 reported figure), every avoided excess bed-day is directly quantifiable. The Command Center computes bed-day value at risk live from hours past EDD, so the financial case updates itself in front of the audience.

## 10. 2026 Feature Layer

- Explainable AI: per-patient SHAP contributions computed from the trained model itself, shown in the patient record as how each admission variable moved the prediction above or below the hospital baseline. Meets the transparency expectations of the EU AI Act style governance frameworks and clinical AI committees.
- What-if simulator: operators apply an action (TPA approval, result filed, documentation completed, procedure completed) to the live engine and watch readiness, forecast, and revenue at risk update instantly. Every applied action is written to the audit trail.
- Net census projection: 48-hour occupancy line combining admission-side day-of-week seasonality with probability-weighted discharge-side releases, drawn against commissioned capacity.
- Command palette: instant keyboard search (Cmd+K or Ctrl+K) across patients, wards, views, and actions.
- One-click HL7 FHIR R4 export: the live census as a Bundle of RiskAssessment resources with the calibrated discharge window and readmission probability, generated from live state.
- Immutable audit trail: every classification change, escalation, event, and operator action timestamped and exportable as CSV, supporting JCI information management evidence requirements.
- Projector mode: high-contrast dark theme tuned for stage projection, one key.
- Accessibility: keyboard-complete operation, focus states, live regions for the event feed, and a shortcut reference overlay, aligned to WCAG 2.2 AA intent.

## 11. Roadmap

- Phase 2: Prophet-based admission-side demand forecast joined with the discharge-side release forecast for a full net-census projection.
- Phase 2: transformer NLP for nursing notes and discharge summaries.
- Phase 3: transfer learning across hospital sites with federated training, so no patient data leaves any site.
- Phase 3: OPD to IPD conversion prediction for pre-emptive bed allocation.
