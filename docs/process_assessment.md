# Process Assessment: Service Request Intake → Dispatch → Resolution

*Business-analyst deliverable built on the analysis in this repo (NYC 311, 2019, 2,395,171 requests). It has the same structure I would use for an internal process (IT tickets, order exceptions, warranty claims, field service).*

## 1. Scope and objective

| Item | Detail |
|---|---|
| Process | Request intake (phone, web, app) → routing to the owning team → field visit or review → closure with outcome |
| In scope | All 2019 service requests, top 7 agencies (90% of volume) for deep dives |
| Out of scope | Work-order execution inside each agency, staffing costs (not public) |
| Objective | Cut avoidable work, raise the share of requests that end in a fix, and meet due dates more often |
| Stakeholders | Intake (311 call center and digital channels), agency dispatch teams, field inspectors, operations analytics, IT (CRM owners) |

## 2. As-is process

```mermaid
flowchart LR
    A[Resident reports issue<br/>phone 47% · web 22% · app 15%] --> B[311 creates case<br/>free-text + complaint type]
    B --> C{Routed to agency}
    C -->|1.2% wrong agency| C2[Rerouted / closed]
    C --> D[Queue: first in, first out]
    D --> E[Field visit or review]
    E --> F1[Action taken 21.5%]
    E --> F2[No issue found 30.8%]
    E --> F3[Gone or self-resolved 7.8%]
    E --> F4[No access 4.9%]
    B -->|4.1% duplicates| F5[Closed as duplicate]
    B -->|1.2% incomplete| F6[Closed: insufficient info]
    F1 & F2 & F3 & F4 & F5 & F6 & C2 --> G[Close with free-text note<br/>28.5% have no usable outcome]
```

## 3. Pain points (quantified)

| # | Pain point | Evidence | Root cause (hypothesis) |
|---|---|---|---|
| P1 | Duplicate cases | 97,106 closed as duplicates; 21.8% of heat/hot-water complaints | No check for an open case at the same address and type at intake |
| P2 | Wasted visits (no access) | 117,474 cases; 14.7% of heat complaints, 25.5% of unsanitary-condition complaints | Visits not confirmed with the tenant beforehand |
| P3 | Slow response erodes outcomes | NYPD action rate 30–33% (<2h) vs 15% (8–24h); 39% of cases took 4h+ | First-in-first-out queue; no priority by likely outcome |
| P4 | Incomplete requests | App requests are incomplete 4.1% of the time vs 0.7% by phone | Optional fields in app form; no address validation |
| P5 | Unmeasurable outcomes | 28.5% of closures have no usable outcome code; phone has 10.6% with no description | Free-text closure notes; no mandatory outcome field |
| P6 | Missed due dates | HPD 21%, DPR 64% closed by due date; DPR had 37,300 2019 requests open at year end | Seasonal peaks (heat season 2.5x) without matching capacity; long-tail cases unmanaged |
| P7 | Data integrity | 15,346 closed before creation; due dates missing after June; 31-day HPD intake gap | System migration and no validation rules on timestamps |

## 4. To-be process

```mermaid
flowchart LR
    A[Request] --> V[Validate required fields<br/>+ address lookup]
    V --> DU{Open case same<br/>address + type?}
    DU -->|yes| L[Link to existing case<br/>notify resident]
    DU -->|no| R[Rules-based routing<br/>by complaint type + location]
    R --> S[Score SLA risk at intake]
    S --> Q[Priority queue:<br/>high risk / time-sensitive first]
    Q --> P[Pre-visit access confirmation<br/>for inspections]
    P --> E[Visit / review]
    E --> C[Close with mandatory<br/>standard outcome code]
    C --> M[Weekly KPI dashboard]
```

## 5. Requirements

| ID | Requirement | Priority | Pain point | Acceptance criteria |
|---|---|---|---|---|
| FR-01 | On submit, search open cases with the same normalized address and complaint type; if found, link the new request instead of creating a case | Must | P1 | Duplicate closures drop ≥50% in pilot complaint types |
| FR-02 | Make address (validated against the city address file), complaint type and contact method required on web and app forms | Must | P4 | Incomplete closures from app/web ≤1% |
| FR-03 | Maintain a routing table (complaint type × location → owning agency) with an owner and quarterly review | Should | P1, P3 | Wrong-agency closures ≤0.5% |
| FR-04 | Compute an SLA-risk score at case creation and expose it in the dispatch queue | Should | P3, P6 | Top-40% risk queue contains ≥75% of breaches (back-tested) |
| FR-05 | Send an automated text or call to confirm access 24h before an inspection; offer reschedule | Should | P2 | No-access closures down ≥20% in pilot |
| FR-06 | Replace free-text closure with a mandatory outcome code (7 values) plus optional note | Must | P5 | 100% of closures coded; free-text-only closures = 0 |
| FR-07 | Reject records where close time < create time; require a due date on every case type that has an SLA | Must | P7 | Timestamp errors = 0; due-date coverage 100% |
| NFR-01 | Duplicate lookup and risk scoring add <300 ms to intake | Must | – | Measured at p95 |
| NFR-02 | KPI dashboard refreshes daily from the case system | Should | – | Data latency <24h |

## 6. KPI definitions

| KPI | Definition | 2019 baseline | Target (year 1) |
|---|---|---|---|
| Fix rate | Cases closed as "Action taken" / all closed cases | 21.5% | 25% |
| Avoidable-case rate | Duplicate + incomplete + wrong agency + no access / all cases | 11.4% | ≤8% |
| SLA attainment | Closed on or before due date / cases with a due date | 88% (NYPD), 64% (DPR), 21% (HPD) | +10 pts each |
| Time to close (P90) | 90th percentile of close − create, by agency | e.g. DOB 111 days | −25% |
| Outcome-code coverage | Closures with a standard outcome code / all closures | 71.5% | 100% |
| Open cases older than 30 days | Count at end of week, by agency | DPR ~37K (2019 cohort) | −30% |

## 7. Business case and rollout

| Phase | Scope | Cases avoided / yr (est.) | Effort |
|---|---|---|---|
| 1 (0–3 months) | FR-02 form validation, FR-06 outcome codes, FR-07 data rules | 12,400 – 18,500 | Low: configuration in CRM / forms |
| 2 (3–6 months) | FR-01 duplicate linking (start with heat/hot water, water system, noise) | 48,600 – 77,700 | Medium: address normalization + lookup |
| 3 (6–9 months) | FR-03 routing table, FR-05 access confirmation pilot (HPD, DOB) | 35,000 – 62,700 | Medium |
| 4 (9–12 months) | FR-04 risk-scored queue, piloted in one NYPD precinct group vs control | +41,700 fixes if the response-time effect holds | Medium: model + queue change, A/B pilot |

**Total avoidable cases: 96,000 – 158,900 a year.** The assumptions per lever are in `tables/business_case.csv`. To convert this to dollars, multiply by the cost per case or visit from the operation's own labor data.

## 8. Risks and open questions

- The response-time effect is observational. Validate it with a randomized dispatch pilot before scaling FR-04.
- Duplicate linking must not hide new conditions. Allow residents to add details to the linked case and audit a sample of linked cases weekly.
- Outcome codes need training and a short code list, or "Other" will replace free text as the dumping ground.
