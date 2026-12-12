"""Service-request process analysis: NYC 311, 2019 (2.4M real cases).

Inputs (all produced by the SQL in sql/ on BigQuery public data):
  data/agency_outcomes_full.json   full-year aggregates (query 01)
  data/cases_sample_10pct.csv.gz   10% hash sample of cases (query 02)
  data/daily_arrivals_closures.csv daily flow by agency (query 03)
Outputs: tables/*.csv, charts/*.png, dashboard.html, results.json
"""
import json
import warnings

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score

warnings.filterwarnings("ignore")
plt.rcParams.update({"figure.dpi": 130, "axes.spines.top": False, "axes.spines.right": False, "font.size": 10})
BLUE, GREEN, RED, GREY, AMBER = "#1a73e8", "#34a853", "#d93025", "#9aa0a6", "#f29900"
SCALE = 10  # sample is 10% of cases

FAILURE = ["No issue found", "Gone or self-resolved", "No access", "Duplicate", "Wrong agency", "Incomplete request"]
NO_CODE = ["Info or admin close", "No outcome recorded"]
OUT_ORDER = ["Action taken"] + FAILURE + NO_CODE
OUT_COL = {"Action taken": GREEN, "No issue found": "#f6aea9", "Gone or self-resolved": "#ee675c", "No access": RED,
           "Duplicate": "#a50e0e", "Wrong agency": "#7f2b1f", "Incomplete request": "#5c1a12",
           "Info or admin close": "#dadce0", "No outcome recorded": "#bdc1c6"}
R = {}

# ---------------------------------------------------------------- full-year aggregates
full = json.load(open("data/agency_outcomes_full.json"))
ao = pd.DataFrame(full["agency_outcome"])
ag = pd.DataFrame(full["agency"])
ct = pd.DataFrame(full["complaint"])
dq = full["dq"]
N = dq["n"]

mix = ao.groupby("outcome").n.sum().reindex(OUT_ORDER).fillna(0)
R["cases_2019"] = N
R["outcome_mix"] = (mix / mix.sum()).round(4).to_dict()
R["failure_demand_share"] = round(mix[FAILURE].sum() / mix.sum(), 4)
R["failure_demand_cases"] = int(mix[FAILURE].sum())
R["no_outcome_code_share"] = round(mix[NO_CODE].sum() / mix.sum(), 4)
R["action_taken_share"] = round(mix["Action taken"] / mix.sum(), 4)

ag["closed_pct"] = ag.closed / ag.n
ag["sla_met_pct"] = np.where(ag.due_n >= 1000, ag.due_met / ag.due_n.replace(0, np.nan), np.nan)
piv = ao.pivot_table(index="agency", columns="outcome", values="n", aggfunc="sum").fillna(0)
piv = piv.reindex(columns=OUT_ORDER).fillna(0)
ag = ag.merge((piv[FAILURE].sum(axis=1) / piv.sum(axis=1)).rename("failure_share"), left_on="agency", right_index=True, how="left")
ag = ag.merge((piv["Action taken"] / piv.sum(axis=1)).rename("action_share"), left_on="agency", right_index=True, how="left")
ag["p90_to_median"] = ag.p90 / ag.med.replace(0, np.nan)
kpi = ag[["agency", "n", "closed_pct", "med", "p90", "p90_to_median", "mean_h", "due_n", "sla_met_pct", "action_share", "failure_share"]]
kpi.round(3).to_csv("tables/agency_kpis.csv", index=False)

for c in ["dup", "inc", "wrong", "noacc", "gone", "noissue", "action"]:
    ct[c + "_pct"] = ct[c] / ct.n
ct["failure_pct"] = ct[["dup", "inc", "wrong", "noacc", "gone", "noissue"]].sum(axis=1) / ct.n
ct["sla_met_pct"] = np.where(ct.due_n >= 500, ct.due_met / ct.due_n.replace(0, np.nan), np.nan)
ct[["complaint_type", "agency", "n", "med", "p90", "action_pct", "failure_pct", "noissue_pct", "gone_pct", "noacc_pct", "dup_pct", "sla_met_pct"]].round(3).to_csv("tables/complaint_type_kpis.csv", index=False)

R["data_quality"] = {
    "never_closed": dq["no_close"], "closed_before_created": dq["close_before_create"],
    "zero_duration": dq["zero_duration"], "created_exactly_midnight": dq["midnight_created"],
    "closed_before_2019": dq["closed_pre2019"], "status_not_closed": dq["not_closed_status"],
}

# chart 1: outcome mix by agency (top 8 by volume)
top = ag.nlargest(8, "n").agency.tolist()
p = piv.loc[top]
p = p.div(p.sum(axis=1), axis=0)
fig, ax = plt.subplots(figsize=(9, 4.4))
left = np.zeros(len(p))
for o in OUT_ORDER:
    ax.barh(p.index, p[o], left=left, color=OUT_COL[o], label=o, edgecolor="white", linewidth=0.5)
    left += p[o].values
ax.invert_yaxis()
ax.set_xlim(0, 1)
ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0%}"))
ax.set_title(f"How 2.4M service requests ended: only {R['action_taken_share']:.0%} led to action;\n"
             f"{R['failure_demand_share']:.0%} ended without a fix (red), {R['no_outcome_code_share']:.0%} carry no usable outcome (grey)",
             loc="left", fontsize=10.5)
ax.legend(ncol=3, fontsize=7.5, frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.08))
plt.tight_layout()
plt.savefig("charts/01_outcome_mix_by_agency.png")
plt.close()

# ---------------------------------------------------------------- case-level sample
d = pd.read_csv("data/cases_sample_10pct.csv.gz", parse_dates=["created", "closed", "due"])
d["h"] = (d.closed - d.created).dt.total_seconds() / 3600
d.loc[d.h < 0, "h"] = np.nan
d["hour"] = d.created.dt.hour
d["dow"] = d.created.dt.dayofweek
d["month"] = d.created.dt.month
R["sample_cases"] = len(d)
R["sample_check_failure_share"] = round(d.outcome.isin(FAILURE).mean(), 4)

# --- A. Response time vs outcome, NYPD quality-of-life complaints
nypd = d[(d.agency == "NYPD") & d.h.notna() & (d.h <= 72)].copy()
keep = nypd.complaint_type.value_counts()
nypd = nypd[nypd.complaint_type.isin(keep[keep >= 1000].index)]
bins = [0, 1, 2, 4, 8, 24, 72]
labels = ["<1h", "1-2h", "2-4h", "4-8h", "8-24h", "24-72h"]
nypd["resp"] = pd.cut(nypd.h, bins, labels=labels, include_lowest=True).astype(str)
nypd["action"] = (nypd.outcome == "Action taken").astype(int)
nypd["gone"] = (nypd.outcome == "Gone or self-resolved").astype(int)
nypd["night"] = ((nypd.hour >= 22) | (nypd.hour < 6)).astype(int)
nypd["weekend"] = (nypd.dow >= 5).astype(int)
res = {}
for y in ["action", "gone"]:
    m = smf.logit(f"{y} ~ C(resp, Treatment('<1h')) + C(complaint_type) + C(borough) + night + weekend + C(month)", data=nypd).fit(disp=0, cov_type="HC1")
    # standardized (average predicted) rate if every case had response bin b
    std = {}
    for b in labels:
        t = nypd.copy()
        t["resp"] = b
        std[b] = float(m.predict(t).mean())
    res[y] = std
    res[y + "_p_8_24"] = float(m.pvalues[[k for k in m.params.index if "8-24h" in k][0]])
rt = pd.DataFrame({"response": labels, "cases": [int((nypd.resp == b).sum()) for b in labels],
                   "raw_action": [nypd.action[nypd.resp == b].mean() for b in labels],
                   "adj_action": [res["action"][b] for b in labels], "adj_gone": [res["gone"][b] for b in labels]})
rt.round(4).to_csv("tables/nypd_response_time_effect.csv", index=False)
fast = (res["action"]["<1h"] + res["action"]["1-2h"]) / 2
slow_mask = nypd.resp.isin(["4-8h", "8-24h", "24-72h"])
slow_cases_full = int(slow_mask.sum() * SCALE)
extra_actions = sum((fast - res["action"][b]) * (nypd.resp == b).sum() * SCALE for b in ["4-8h", "8-24h", "24-72h"])
R["nypd_response"] = {
    "cases_in_model_sample": int(len(nypd)),
    "adj_action_rate": {k: round(v, 4) for k, v in res["action"].items()},
    "adj_gone_rate": {k: round(v, 4) for k, v in res["gone"].items()},
    "p_value_8_24h_vs_lt1h_action": res["action_p_8_24"],
    "cases_responded_after_4h_full_year": slow_cases_full,
    "share_after_4h": round(slow_mask.mean(), 4),
    "extra_actionable_outcomes_if_under_2h": int(round(extra_actions, -2)),
}
fig, ax = plt.subplots(figsize=(8, 4))
x = np.arange(len(labels))
ax.plot(x, rt.adj_action, marker="o", color=GREEN, lw=2, label="Action taken (summons / fixed)")
ax.plot(x, rt.adj_gone, marker="o", color=RED, lw=2, label="Gone on arrival")
for i in range(len(labels)):
    up = rt.adj_action[i] >= rt.adj_gone[i]
    ax.annotate(f"{rt.adj_action[i]:.0%}", (x[i], rt.adj_action[i]), textcoords="offset points", xytext=(0, 7 if up else -14), ha="center", fontsize=8, color=GREEN)
    ax.annotate(f"{rt.adj_gone[i]:.0%}", (x[i], rt.adj_gone[i]), textcoords="offset points", xytext=(0, -14 if up else 7), ha="center", fontsize=8, color=RED)
ax.set_xticks(x, [f"{l}\n(n={c:,})" for l, c in zip(labels, rt.cases)], fontsize=8)
ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0%}"))
ax.set_ylim(0, max(rt.adj_action.max(), rt.adj_gone.max()) + 0.08)
ax.set_xlabel("Time from request to police response (closed)")
ax.set_title("Slower response = fewer problems fixed: NYPD noise & parking requests\n(adjusted for complaint type, borough, time of day, weekend, month)", loc="left", fontsize=10.5)
ax.legend(frameon=False, fontsize=8.5)
plt.tight_layout()
plt.savefig("charts/02_response_time_vs_outcome.png")
plt.close()

# --- B. SLA breach risk at intake (cases with a due date)
# due dates are only populated for cases created Jan-Jun 2019 (see data-quality notes)
s = d[d.due.notna() & (d.created < "2019-07-01")].copy()
s["breach"] = ((s.closed > s.due) | s.closed.isna()).astype(int)
topct = s.complaint_type.value_counts().index[:60]
s["ctype"] = np.where(s.complaint_type.isin(topct), s.complaint_type, "Other")
feats = ["agency", "ctype", "channel", "borough", "hour", "dow", "month"]
X = s[feats].copy()
for c in ["agency", "ctype", "channel", "borough"]:
    X[c] = X[c].fillna("NA").astype("category")
train = s.created < "2019-05-01"
clf = HistGradientBoostingClassifier(categorical_features="from_dtype", max_iter=300, learning_rate=0.06, max_leaf_nodes=31, random_state=7)
clf.fit(X[train], s.breach[train])
pt = clf.predict_proba(X[~train])[:, 1]
yt = s.breach[~train].values
auc = roc_auc_score(yt, pt)
# baseline: historical breach rate of the complaint type (train period)
base_rate = s[train].groupby("ctype").breach.mean()
pb = s[~train].ctype.map(base_rate).fillna(s.breach[train].mean()).values
auc_base = roc_auc_score(yt, pb)
order = np.argsort(-pt)
cum = np.cumsum(yt[order]) / yt.sum()
ob = np.argsort(-pb)
cumb = np.cumsum(yt[ob]) / yt.sum()
k20 = int(0.2 * len(yt))
caps = {f"top{q}": (round(float(cum[int(q/100*len(yt))-1]),4), round(float(cumb[int(q/100*len(yt))-1]),4)) for q in (5,10,20,30,40,50)}
R["due_date_coverage_by_month"] = d[d.due.notna()].groupby(d.created.dt.month).size().to_dict()
R["sla_model"] = {
    "cases_with_due_date_sample": int(len(s)), "breach_rate": round(s.breach.mean(), 4),
    "train_cases": int(train.sum()), "test_cases": int((~train).sum()), "test_period": "2019-05-01 to 2019-06-30",
    "auc_model": round(auc, 4), "auc_complaint_type_baseline": round(auc_base, 4),
    "top20_capture_model": round(float(cum[k20 - 1]), 4), "top20_capture_baseline": round(float(cumb[k20 - 1]), 4), "top5_precision": round(float(yt[order[:int(0.05*len(yt))]].mean()), 4),
    "test_breach_rate": round(float(yt.mean()), 4), "capture_model_vs_baseline": caps,
}
fig, ax = plt.subplots(figsize=(6.2, 4.4))
xs = np.arange(1, len(yt) + 1) / len(yt)
ax.plot(xs, cum, color=BLUE, lw=2, label=f"Intake risk model (AUC {auc:.2f})")
ax.plot(xs, cumb, color=AMBER, lw=1.6, label=f"Complaint-type average (AUC {auc_base:.2f})")
ax.plot([0, 1], [0, 1], color=GREY, ls="--", lw=1, label="Random")
k40 = int(0.4 * len(yt))
ax.axvline(0.4, color=GREY, lw=0.8)
ax.annotate(f"Flag 40% of requests:\nmodel catches {cum[k40-1]:.0%} of breaches\nvs {cumb[k40-1]:.0%} with type averages", (0.4, cum[k40 - 1]), xytext=(0.48, 0.38),
            arrowprops=dict(arrowstyle="->", color="black", lw=0.8), fontsize=8.5)
ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0%}"))
ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0%}"))
ax.set_xlabel("Share of new requests flagged (highest risk first)")
ax.set_ylabel("Share of SLA breaches caught")
ax.set_title("Flagging at-risk requests the moment they arrive\n(trained Jan–Apr 2019, tested on unseen May–Jun 2019 requests)", loc="left", fontsize=10.5)
ax.legend(frameon=False, fontsize=8, loc="lower right")
plt.tight_layout()
plt.savefig("charts/04_sla_risk_gains.png")
plt.close()

# --- C. SLA attainment & cycle-time spread by agency (full data)
k = kpi.dropna(subset=["sla_met_pct"]).sort_values("sla_met_pct")
fig, axes = plt.subplots(1, 2, figsize=(10, 4.2), gridspec_kw={"width_ratios": [1, 1.2]})
ax = axes[0]
ax.barh(k.agency, k.sla_met_pct, color=[RED if v < 0.6 else (AMBER if v < 0.85 else GREEN) for v in k.sla_met_pct])
for i, (v, n_) in enumerate(zip(k.sla_met_pct, k.due_n)):
    ax.text(v + 0.01, i, f"{v:.0%}  (n={n_:,})", va="center", fontsize=7.5)
ax.set_xlim(0, 1.3)
ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0])
ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0%}"))
ax.set_title("Closed by the published due date", loc="left", fontsize=10)
ax = axes[1]
kk = kpi[kpi.n >= 20000].sort_values("med")
ax.hlines(kk.agency, kk.med / 24, kk.p90 / 24, color=GREY, lw=2)
ax.scatter(kk.med / 24, kk.agency, color=BLUE, zorder=3, label="Median")
ax.scatter(kk.p90 / 24, kk.agency, color=RED, zorder=3, label="90th percentile")
ax.set_xscale("log")
ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:g}"))
ax.set_xlabel("Days from request to close (log scale)")
ax.set_title("Cycle time: the long tail is the problem", loc="left", fontsize=10)
ax.legend(frameon=False, fontsize=8)
plt.tight_layout()
plt.savefig("charts/03_sla_and_cycle_time_by_agency.png")
plt.close()

# --- D. Flow: arrivals vs closures, WIP, Little's law (HPD + DOB + DPR)
flow = pd.read_csv("data/daily_arrivals_closures.csv", parse_dates=["d"])
wk = flow[(flow.d >= "2018-10-08") & (flow.d <= "2019-12-29")].groupby(["agency", pd.Grouper(key="d", freq="W-MON")])[["arrivals", "closures"]].sum().reset_index()
days = pd.date_range("2019-01-01", "2019-12-31", freq="D")
wip = {}
for a in ["HPD", "DOB", "DPR", "DOT", "DSNY", "NYPD"]:
    x = d[d.agency == a]
    c = x.created.values
    e = x.closed.fillna(pd.Timestamp("2099-01-01")).values
    wip[a] = [int(((c <= t) & (e > t)).sum() * SCALE) for t in (days + pd.Timedelta(hours=23, minutes=59)).values]
wipdf = pd.DataFrame(wip, index=days)
wipdf.to_csv("tables/daily_open_cases_wip.csv")
little = []
for a in wip:
    x = d[(d.agency == a) & d.h.notna()]
    lam = len(d[d.agency == a]) * SCALE / 365
    W = x.h.mean() / 24
    little.append({"agency": a, "arrivals_per_day": round(lam), "mean_days_open": round(W, 2),
                   "littles_law_wip": round(lam * W), "observed_avg_wip_h2": int(wipdf[a]["2019-07-01":].mean())})
pd.DataFrame(little).to_csv("tables/littles_law_check.csv", index=False)
R["littles_law"] = little
R["dpr_wip_peak"] = int(wipdf["DPR"].max())
R["dpr_wip_dec31"] = int(wipdf["DPR"].iloc[-1])
h = wk[wk.agency == "HPD"]
R["hpd_peak_week_arrivals"] = int(h.arrivals.max())
hd = flow[flow.agency == "HPD"].set_index("d").arrivals
gap = hd["2019-06-01":"2019-08-31"]
gap = gap[gap < 50]
R["hpd_intake_gap"] = {"first_day": str(gap.index.min().date()), "last_day": str(gap.index.max().date()), "days_with_<50_arrivals": int(len(gap)),
                       "avg_daily_arrivals_apr_jun": int(hd["2019-04-01":"2019-06-27"].mean()), "avg_daily_arrivals_aug_dec": int(hd["2019-08-01":"2019-12-31"].mean())}
R["hpd_spring_week_arrivals_median"] = int(h[(h.d >= "2019-04-01") & (h.d <= "2019-06-24")].arrivals.median())
fig, axes = plt.subplots(2, 1, figsize=(9, 5.4), sharex=True)
ax = axes[0]
ax.plot(h.d, h.arrivals, color=BLUE, label="New requests / week")
ax.plot(h.d, h.closures, color=GREEN, label="Closed / week")
ax.fill_between(h.d, h.arrivals, h.closures, where=h.arrivals > h.closures, color=RED, alpha=0.15, label="Backlog growing")
ax.axvspan(pd.Timestamp(R["hpd_intake_gap"]["first_day"]), pd.Timestamp(R["hpd_intake_gap"]["last_day"]), color=GREY, alpha=0.25, label="Intake data gap")
ax.set_title(f"Housing (HPD): heat season brings {R['hpd_peak_week_arrivals'] / R['hpd_spring_week_arrivals_median']:.1f}x spring demand (peak {R['hpd_peak_week_arrivals']:,}/week vs {R['hpd_spring_week_arrivals_median']:,})", loc="left", fontsize=10)
ax.legend(frameon=False, fontsize=8, ncol=4)
ax = axes[1]
for a, col in [("HPD", BLUE), ("DOB", AMBER), ("DPR", RED)]:
    ax.plot(wipdf.index, wipdf[a], color=col, label=a)
ax.set_title(f"Open cases at end of day (2019 requests): Parks (DPR) open cases climbed to {wipdf['DPR'].max():,} and stayed there", loc="left", fontsize=10)
ax.legend(frameon=False, fontsize=8, ncol=3)
plt.tight_layout()
plt.savefig("charts/05_flow_and_backlog.png")
plt.close()

# --- E. Arrival heatmap (day x hour) for staffing
hm = d.groupby(["dow", "hour"]).size().unstack(fill_value=0) * SCALE / 52
fig, ax = plt.subplots(figsize=(9, 3.2))
im = ax.imshow(hm.values, aspect="auto", cmap="Blues")
ax.set_yticks(range(7), ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])
ax.set_xticks(range(0, 24, 2), [f"{h:02d}" for h in range(0, 24, 2)])
ax.set_xlabel("Hour request created")
plt.colorbar(im, ax=ax, label="Requests per hour (avg)")
pk = hm.stack().idxmax()
ax.set_title(f"When demand arrives: peak {hm.values.max():.0f} requests/hour ({['Mon','Tue','Wed','Thu','Fri','Sat','Sun'][pk[0]]} {pk[1]:02d}:00) vs low of {hm.values.min():.0f}", loc="left", fontsize=10)
plt.tight_layout()
plt.savefig("charts/06_arrival_heatmap.png")
plt.close()
R["arrivals_peak_per_hour"] = round(float(hm.values.max()))
R["arrivals_low_per_hour"] = round(float(hm.values.min()))

# --- F. Channel: incomplete requests & missing outcome codes
ch = pd.crosstab(d.channel, d.outcome, normalize="index")
ch["n_full"] = d.channel.value_counts() * SCALE
ch.round(4).to_csv("tables/channel_outcomes.csv")
R["channel"] = {c: {"share_of_cases": round(d.channel.eq(c).mean(), 4), "incomplete": round(ch.loc[c, "Incomplete request"], 4),
                    "no_outcome_recorded": round(ch.loc[c, "No outcome recorded"], 4)} for c in ["PHONE", "ONLINE", "MOBILE"]}

# ---------------------------------------------------------------- business case
def full_count(o, agencies=None):
    x = ao[ao.outcome == o]
    if agencies:
        x = x[x.agency.isin(agencies)]
    return int(x.n.sum())

mob_inc = int(d[(d.channel.isin(["MOBILE", "ONLINE"])) & (d.outcome == "Incomplete request")].shape[0] * SCALE)
levers = [
    {"lever": "Duplicate check at intake (same address + type while a case is open)", "addressable_cases": full_count("Duplicate"),
     "assumption": "50-80% caught before a case is created", "low": 0.5, "high": 0.8},
    {"lever": "Required-field validation on app/web forms", "addressable_cases": mob_inc,
     "assumption": "60-90% of incomplete app/web requests fixed at submission", "low": 0.6, "high": 0.9},
    {"lever": "Routing rules for wrong-agency requests", "addressable_cases": full_count("Wrong agency"),
     "assumption": "50-75% routed right the first time", "low": 0.5, "high": 0.75},
    {"lever": "Pre-visit access confirmation (text/call) for HPD + DOB inspections", "addressable_cases": full_count("No access", ["HPD", "DOB"]),
     "assumption": "20-40% of no-access visits avoided", "low": 0.2, "high": 0.4},
]
bc = pd.DataFrame(levers)
bc["avoided_low"] = (bc.addressable_cases * bc.low).round(-2).astype(int)
bc["avoided_high"] = (bc.addressable_cases * bc.high).round(-2).astype(int)
bc.drop(columns=["low", "high"]).to_csv("tables/business_case.csv", index=False)
R["business_case"] = {"levers": bc.drop(columns=["low", "high"]).to_dict("records"),
                      "total_avoided_low": int(bc.avoided_low.sum()), "total_avoided_high": int(bc.avoided_high.sum())}

# ---------------------------------------------------------------- process map (Sankey) dashboard
import plotly.graph_objects as go
sk = d.copy()
topa = ["NYPD", "HPD", "DOT", "DSNY", "DEP", "DOB", "DPR"]
sk["ag"] = np.where(sk.agency.isin(topa), sk.agency, "Other agencies")
sk["ch"] = sk.channel.str.title().replace({"Unknown": "Channel unknown", "Other": "Other channel"})
sk["oc"] = sk.outcome.replace({o: "No usable outcome code" for o in NO_CODE})
nodes = list(sk.ch.unique()) + topa + ["Other agencies"] + ["Action taken"] + FAILURE + ["No usable outcome code"]
idx = {n: i for i, n in enumerate(nodes)}
l1 = sk.groupby(["ch", "ag"]).size().reset_index(name="n")
l2 = sk.groupby(["ag", "oc"]).size().reset_index(name="n")
src = [idx[a] for a in l1.ch] + [idx[a] for a in l2.ag]
tgt = [idx[b] for b in l1.ag] + [idx[b] for b in l2.oc]
val = list(l1.n * SCALE) + list(l2.n * SCALE)
ncol = []
for n_ in nodes:
    ncol.append(OUT_COL.get(n_, "#dadce0" if n_ == "No usable outcome code" else BLUE))
lcol = ["rgba(26,115,232,0.18)"] * len(l1) + [("rgba(52,168,83,0.35)" if o == "Action taken" else ("rgba(154,160,166,0.3)" if o == "No usable outcome code" else "rgba(217,48,37,0.25)")) for o in l2.oc]
fig = go.Figure(go.Sankey(node=dict(label=nodes, color=ncol, pad=12, thickness=14), link=dict(source=src, target=tgt, value=val, color=lcol)))
fig.update_layout(title=f"NYC 311, 2019: intake channel → agency → outcome ({N:,} requests; flows scaled from a 10% sample)", font_size=11, height=620)
kt = kpi.sort_values("n", ascending=False).head(12).copy()
rows = "".join(f"<tr><td>{r.agency}</td><td>{r.n:,}</td><td>{r.med/24:.1f}</td><td>{r.p90/24:.1f}</td><td>{'' if pd.isna(r.sla_met_pct) else f'{r.sla_met_pct:.0%}'}</td><td>{r.action_share:.0%}</td><td>{r.failure_share:.0%}</td></tr>" for r in kt.itertuples())
html = f"""<!DOCTYPE html><html><head><meta charset='utf-8'><title>NYC 311 service process dashboard</title>
<style>body{{font-family:-apple-system,Segoe UI,Roboto,sans-serif;max-width:1150px;margin:24px auto;color:#202124;padding:0 16px}}
.k{{display:flex;gap:12px;flex-wrap:wrap}}.k div{{border:1px solid #dadce0;border-radius:8px;padding:10px 14px;min-width:160px}}.k b{{font-size:22px;display:block}}
table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{border-bottom:1px solid #eee;padding:6px;text-align:right}}td:first-child,th:first-child{{text-align:left}}</style></head><body>
<h2>Service-request process: NYC 311, 2019</h2>
<div class='k'><div><b>{N:,}</b>requests</div><div><b>{R['action_taken_share']:.0%}</b>ended in action</div><div><b>{R['failure_demand_share']:.0%}</b>ended without a fix</div><div><b>{R['no_outcome_code_share']:.0%}</b>no usable outcome code</div><div><b>{R['business_case']['total_avoided_low']:,}–{R['business_case']['total_avoided_high']:,}</b>avoidable cases / year</div></div>
{fig.to_html(full_html=False, include_plotlyjs='cdn')}
<h3>Agency KPIs (full 2019 data)</h3><table><tr><th>Agency</th><th>Requests</th><th>Median days</th><th>P90 days</th><th>Closed by due date</th><th>Action taken</th><th>No fix (no issue, gone, no access, duplicate, misrouted, incomplete)</th></tr>{rows}</table>
<p style='color:#5f6368;font-size:12px'>Source: bigquery-public-data.new_york_311. Outcomes classified from resolution text (see sql/01). Due-date share shown only where 1,000+ cases had a due date.</p></body></html>"""
open("dashboard.html", "w").write(html)

json.dump(R, open("results.json", "w"), indent=2, default=float)
print(json.dumps(R, indent=1, default=float))
