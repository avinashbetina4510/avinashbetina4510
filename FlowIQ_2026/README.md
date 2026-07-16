# FlowIQ: Real-Time Length of Stay Intelligence Platform

Predictive Expected Discharge Date engine with confidence intervals, survival analysis, event-driven delay detection, Discharge Readiness Scoring, and 48-hour bed demand forecasting. Built as an intelligence layer on top of existing HMS data. No new data entry, no doctor workflow burden.

## Quick start

```
pip install xgboost lifelines scikit-learn pandas scipy joblib
python run_demo.py
```

The demo trains on 8,000 synthetic MedMantra-shaped discharge records and walks through all four steps of the platform.

## Architecture

```
flowiq/
├── config.py               Schema, delay taxonomy, readiness weights, escalation ladder
├── data_generator.py       Synthetic historical data (delete when real extract is available)
├── edd_model.py            Step 1: XGBoost quantile regression -> EDD with P10-P90 band
├── survival.py             Step 2: Kaplan-Meier discharge probability per cohort
├── delay_engine.py         Step 3: Event-driven detection of 4 auto-detectable delay reasons
├── readiness_forecast.py   Steps 4-5: Readiness Score (4x daily) + 48h bed forecast
└── pipeline.py             FlowIQ orchestrator class
```

## The four calls

```python
from flowiq.pipeline import FlowIQ

fiq = FlowIQ().train(history_df)                 # train on historical discharges
scored = fiq.admit(new_admissions_df)            # EDD + band at moment of admission
curve = fiq.discharge_curve("ONCOLOGY", "TPA")   # P(discharged by day d) for cohort
board = fiq.ward_snapshot(live_census_df, now)   # full live intelligence board
```

`ward_snapshot` returns census, on-track vs delayed counts, delay reasons per patient, escalation levels, readiness scores, expected discharges in 24h/48h hospital-wide and per ward, and the Discharge Executive queue containing only unclassified cases.

## Design decisions

- **Quantile regression, not point regression.** Three XGBoost models at P10/P50/P90 give a learned confidence band. Simple cardiac cases get a narrow band, complex oncology cases a wide one, without any hand-set rules.
- **Survival analysis complements the point estimate.** Kaplan-Meier per specialty and payer cohort answers "what fraction of similar patients are out by day d" so the team plans around a distribution, not a date.
- **Event-driven, not batch.** `delay_engine.evaluate()` is designed to be called on every HMS event (lab result filed, billing stage updated, summary saved). No stale overnight data.
- **Only unclassified cases go to the Discharge Executive.** The four auto-detectable reasons (pending investigation, TPA approval, incomplete documentation, procedure not completed) are handled by the escalation ladder. The Executive sees the 5-8 genuinely unresolvable cases per day.
- **Bed forecast is patient-level.** Expected discharges over 24h/48h come from each live patient's conditional discharge probability given they are still admitted, derived from their own predicted LOS distribution. An admission-side Prophet layer can be added when daily admission counts are extracted.

## Running on real MedMantra data

Prepare one extract with these columns per discharged episode:

| Column | Type | Notes |
|---|---|---|
| diagnosis_group | text | ICD-10 chapter or service-line grouping |
| specialty | text | admitting specialty |
| admission_source | text | WARD / ICU / EMERGENCY / POST_PROCEDURE |
| payer_type | text | CASH / TPA / CORPORATE / GOVT_SCHEME |
| age | number | |
| comorbidity_count | number | count of active comorbidities |
| admission_hour | 0-23 | |
| admission_dow | 0-6 | Monday = 0 |
| los_days | number | training target |
| discharged | 0/1 | 1 for completed episodes |

Then `FlowIQ().train(your_df)` and everything downstream works unchanged. For the live board, the census dataframe additionally carries the operational state columns listed in `delay_engine.py` (open investigations, billing/TPA flags, documentation flags, procedure flags), all of which exist as structured fields in the HMS.

## Model persistence

```python
fiq.save("artifacts/flowiq_edd.joblib")
fiq2 = FlowIQ.load("artifacts/flowiq_edd.joblib", history_df)
```
