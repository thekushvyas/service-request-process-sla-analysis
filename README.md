# Service-Request Process & SLA Analysis: 2.4M Real NYC 311 Cases

**The business question:** a service operation takes in 6,500 requests a day across phone, web and app, routes them to 20+ teams, and sends people out to fix things.
*Where does the process lose time and effort, which requests will miss their deadline, and what should be automated first?*

This project answers that for **every 311 service request New York City received in 2019 (2,395,171 cases)**, using
**BigQuery SQL** on the public `new_york_311` dataset and **Python** (pandas, statsmodels, scikit-learn, Plotly). The same method applies to any
ticketing, order-handling or field-service process: IT service desks, customer service, warranty claims or delivery exceptions.

![Outcome mix](charts/01_outcome_mix_by_agency.png)

## Executive summary

| # | Finding | Evidence |
|---|---|---|
| 1 | **Half of all requests ended without a fix.** | 50% (1.2M) closed as no issue found, gone on arrival, no access, duplicate, misrouted or incomplete. Only **21.5%** ended in an action (repair, summons, pickup). |
| 2 | **28.5% of closures carry no usable outcome code.** | 545K closed with an informational note ("see website", "see notes") and 137K with no description at all, so management cannot measure what those visits achieved. |
| 3 | **Response speed changes the outcome.** | For NYPD noise and parking requests, the chance of action falls from **30–33% when closed within 2 hours to 15% at 8–24 hours**, while "gone on arrival" rises from 9% to 19% (adjusted for complaint type, borough, time and month; p < 0.001). 39% of these requests took more than 4 hours; answering those within 2 hours implies about **41,700 more fixes a year** if the effect is causal. |
| 4 | **SLA breaches can be predicted at intake.** | A gradient-boosting model using only what is known when a request arrives reaches **AUC 0.82** on unseen May–June requests (0.71 for complaint-type averages). Flagging 40% of requests catches **76% of breaches vs 66%**; the riskiest 5% breach **97%** of the time. |
| 5 | **Demand is seasonal and peaky, and backlogs build quietly.** | Housing heat complaints run at **2.5x** spring volume (23,248 vs 9,137 per week). Parks (DPR) still had **37,300 of its 2019 requests open on Dec 31**. Arrivals range from 44 to 577 per hour. |
| 6 | **The data itself needs governance.** | 15,346 cases closed before they were created, 69,436 closed in zero minutes, due dates stop being recorded after June 2019, and HPD intake disappears for 31 days (Jun 28 – Jul 31). |

**Estimated impact of four intake fixes: 96,000–159,000 avoidable cases a year** (see business case).

## Recommendations and business case

| Lever (what to automate or change) | Addressable cases / yr | Assumption | Cases avoided / yr |
|---|---|---|---|
| Duplicate check at intake: same address and type while a case is open | 97,106 | 50–80% caught before a case is created | 48,600 – 77,700 |
| Pre-visit access confirmation (text or call) before HPD and DOB inspections | 102,593 | 20–40% of no-access visits avoided | 20,500 – 41,000 |
| Routing rules for requests sent to the wrong agency | 28,950 | 50–75% routed correctly first time | 14,500 – 21,700 |
| Required-field validation on web and app forms (app requests are incomplete 4.1% of the time vs 0.7% by phone) | 20,590 | 60–90% fixed at submission | 12,400 – 18,500 |
| **Total** | | | **96,000 – 158,900** |

Two more process changes do not avoid cases but raise the share that ends in a fix:

- **Dispatch on risk, not arrival order.** Score each request at intake (`analysis.py`, section B) and work the top-risk queue first. The model needs only fields captured at intake.
- **Replace free-text closures with standard outcome codes** (Action / No issue / Gone / No access / Duplicate / Misrouted / Incomplete). That makes findings 1–3 measurable every week instead of reconstructed from text.

The full process assessment covers the as-is map, pain points, requirements, KPI definitions and rollout plan: **[docs/process_assessment.md](docs/process_assessment.md)**.

![Response time vs outcome](charts/02_response_time_vs_outcome.png)

## Results

**Heat and hot-water complaints (209,833 a year) show how one request type can be mostly rework:** 21.8% duplicates of a building-wide outage already reported, 30.4% "heat restored" before the visit, 14.7% no access; only 3.2% led to action.

| Agency | Requests | Median days to close | 90th pct days | Closed by due date | Action taken | Ended without a fix |
|---|---|---|---|---|---|---|
| NYPD (Police) | 840,891 | 0.12 | 0.47 | 88% | 25% | 69% |
| HPD (Housing) | 449,850 | 4.0 | 23.8 | 21%* | 16% | 71% |
| DOT (Transportation) | 282,020 | 2.0 | 31.2 | 91% | 23% | 14% |
| DSNY (Sanitation) | 273,151 | 2.3 | 12.1 | 1%* | 29% | 25% |
| DEP (Environmental Protection) | 156,073 | 0.9 | 7.8 | – | 4% | 54% |
| DOB (Buildings) | 114,208 | 9.0 | 111.4 | – | 22% | 58% |
| DPR (Parks) | 102,886 | 15.3 | 251.3 | 64% | 29% | 17% |

\*Small or inconsistent due-date samples. The DSNY due date appears to be a placeholder, so treat it as a data-quality issue, not performance.

![SLA and cycle time](charts/03_sla_and_cycle_time_by_agency.png)
![SLA risk model](charts/04_sla_risk_gains.png)
![Flow and backlog](charts/05_flow_and_backlog.png)
![Arrival heatmap](charts/06_arrival_heatmap.png)

**Validation with Little's law** (open cases = arrivals per day × days open): NYPD 1,635 predicted vs 1,629 observed; DSNY 9,409 vs 9,498. The gap for long-cycle agencies (DPR, DOT) shows the backlog was still growing, i.e. the process was not in steady state.

**Interactive process map:** [live dashboard](https://thekushvyas.github.io/service-request-process-sla-analysis/dashboard.html) (`dashboard.html`) (Sankey: intake channel → agency → outcome, plus the KPI table).

## Method

1. **SQL in BigQuery** (`sql/`)
   - `01_case_outcomes_sla.sql` reads all 2.4M 2019 cases. It classifies each closure into one of 9 outcomes with ordered regular-expression rules on the resolution text, then aggregates cycle time (median, P90), SLA attainment and outcome mix by agency, complaint type and channel, plus data-quality counts.
   - `02_case_sample_10pct.sql` draws a deterministic 10% sample (`FARM_FINGERPRINT` hash, 239,887 cases) for case-level modeling. The sample reproduces the full-data share of requests ended without a fix (49.9% vs 50.0%).
   - `03_daily_arrivals_closures.sql` builds daily arrivals and closures by agency for flow and backlog analysis.
2. **Response time vs outcome:** logistic regressions with complaint-type, borough, month, night and weekend controls and robust standard errors. Rates are standardized (average predicted probability) per response-time band.
3. **SLA risk model:** `HistGradientBoostingClassifier` on intake-time features only (agency, complaint type, channel, borough, hour, weekday, month). It uses a time-based split (train Jan–Apr, test May–Jun 2019) so the test mimics real deployment.
4. **Flow:** daily open-case counts, Little's-law check, weekly arrival vs closure gaps, and a day × hour arrival heatmap for staffing.

**Limits:**
- Time to close is a proxy for response time, and the response-time results are observational. Busier periods may both slow responses and change outcomes, so treat the effect as a strong signal to test (for example in a dispatch pilot) rather than proof.
- The outcome rules are text-based and were written from the 45 most common resolution messages. Uncommon messages fall into "Info or admin close".
- Labor cost per visit is not public, so the business case is expressed in cases, not dollars.

```
sql/                         BigQuery SQL (outcome classification, SLA, sample, daily flow)
data/                        query outputs: full-year aggregates, 10% case sample (csv.gz), daily flow
analysis.py                  all models, tables and charts (~15 seconds)
tables/                      agency & complaint KPIs, response-time effect, Little's law, business case
docs/process_assessment.md   as-is / to-be process, pain points, requirements, KPIs, roadmap
dashboard.html               interactive Sankey process map + KPI table
results.json                 every number quoted above
```

**Run:** `pip install pandas numpy matplotlib statsmodels scikit-learn plotly` then `python analysis.py`.
Data: NYC Open Data 311 Service Requests via `bigquery-public-data.new_york_311.311_service_requests`.

*Built with AI assistance (Claude); every number is a real output of the SQL and code in this repo.*
