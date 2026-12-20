# Generated from: file4.ipynb
# Converted at: 2026-12-20T13:34:51.400Z
# Next step (optional): refactor into modules & generate tests with RunCell
# Quick start: pip install runcell

# # EMT Madrid: File 4, transition trajectory 2026–2035 (Objective 3)
# This notebook builds **File_4.csv**: 20 rows (2026–2035 × scenario 0 and 1) with the year-end fleet by technology, annual energy, CNG, CO2, CO2 avoided and capex.
# 
# **Inputs (upload them into Colab's file pane, no zip needed):**
# * `vehicles.csv`: EMT fleet history ("Histórico de flota de autobuses", EMT open-data portal). Downloaded automatically from the official link if it is not uploaded
# * `File_2.csv` and `File_3.csv`: outputs of the Objective 1 notebook (line plan and depot plan)
# 
# **How the model works:** a vehicle-by-vehicle stock model. Every bus in service on 31-Dec-2025 is followed year by year: buses retire (end of life, or early in S1), new buses are bought to replace them and to keep the fleet at its target size. Purchases and retirements are therefore explicit, as the brief requires, and `fleet_total` is their result, not their source.
# 
# Provenance labels: **V** verified from a cited source · **D** derived from source data · **P** proxy · **A** assumption.


import os, glob, math, json
import numpy as np, pandas as pd
pd.set_option("display.width", 220); pd.set_option("display.max_columns", 30)

def find(name_keys):
    """Find an uploaded file by name fragments in the usual Colab locations."""
    for d in [".", "/content", "data", "/content/data", "outputs", "/content/outputs"]:
        for f in sorted(glob.glob(os.path.join(d, "*"))):
            b = os.path.basename(f).lower()
            if all(k in b for k in name_keys): return f
    raise FileNotFoundError(f"Upload a file whose name contains {name_keys}")

# Fleet history: official EMT open-data file (downloaded automatically if not uploaded)
FLEET_URL = ("https://datos.emtmadrid.es/dataset/071db69e-5e59-4ceb-a6da-92d895f56b62/resource/"
             "48d59bf3-93a8-48b7-96bd-cf78cc7c902b/download/vehicles.csv")
try:
    FLEET_FILE = find(["vehicles"])
except FileNotFoundError:
    import urllib.request; urllib.request.urlretrieve(FLEET_URL, "vehicles.csv"); FLEET_FILE = "vehicles.csv"
    print("Downloaded fleet history from", FLEET_URL)
F2_FILE, F3_FILE = find(["file_2"]), find(["file_3"])
print("Inputs:", FLEET_FILE, "|", F2_FILE, "|", F3_FILE)

# ## 1. Parameters
# Fixed parameters come from Section 4.5 of the brief and must not be changed in the mandatory output. Every other value is labelled and tested in Section 7.


# --- Fixed by the brief (Section 4.5) ---
KWH_KM   = {"Standard": 1.30, "Articulated": 1.85}    # battery energy per km
CNG_KG_KM = {"Standard": 0.45, "Articulated": 0.65}
CHG_EFF  = 0.90                                       # grid → battery
BUS_PRICE_MEUR = {"Standard": 0.615, "Articulated": 0.800}   # EMT tender maximum, excl. VAT
SERVICE_DAYS = 365                                    # annualisation: 365 equivalent service days
# --- Emission factors (same as File 2) ---
CNG_CO2_KG_PER_KG = 2.730     # D: MITECO inventory, tank-to-wheel
GRID_T_PER_MWH   = 0.1084     # D: REE 2025 Spanish generation average (108.4 g/kWh), held constant 2026–2035

# --- Fleet ---
BASELINE_DATE = pd.Timestamp("2025-12-31")
LIFE_YEARS = 15               # D: median age at exit of the CNG buses retired in 2026 = 14.9 years (fleet file); A for BEV/H2
FLEET_TARGET = 2210           # A: keep the 31-Dec-2025 fleet (1,994 peak buses + 9.8% reserve) from 2027
ART_TARGET = 85               # A: keep the articulated (18 m) fleet at its 2025 size: retired articulated buses are replaced by articulated BEV
CONTRACTED = {2026: {"Standard": 30, "Articulated": 0},      # V: EMT 2025 tender, 30 standard BEV for 2026 (TED 809938-2025)
              2027: {"Standard": 60, "Articulated": 30}}     # V: rest of the 120-bus order (90 standard + 30 articulated, Solaris → line 34)
S0_PACE = round((462 - 81) / 5)   # D: 2021–2025 average net increase in ZE buses (fleet history) = 76.2 → 76 per year
NO_NEW_CNG = True                 # V: EMT bought its last CNG buses in 2023 (Ayto. Madrid, 29-08-2023) → every replacement is BEV

# --- S1: zero-emission share of the fleet each year-end, from File 2 (cumulative peak buses electrified / total) ---
# computed in Section 2

# --- Infrastructure capex ---
POINTS_2025 = 313                 # V: EMT charging points at end-2025
ACTIVE_RATIO = 1994 / 2210        # D: active buses / fleet → one charging position per ACTIVE electric bus (brief 4.5)
EUR_PER_POINT_M = 0.10            # D: Carabanchel phase 3 €11.3M / 118 points = €0.096M; Sanchinarro €12.58M / 114 = €0.110M (incl. works, chargers, transformers)
SANCHINARRO_2026 = (114, 12.58)   # V: committed 2026 works (points, M€)
GRID_EUR_PER_MW_M = 0.50          # A: external grid reinforcement per MW of connection deficit (sensitivity 0.25–1.0)
LA_ELIPA_MEUR = 112.12            # V: La Elipa rebuild contract (OHLA–Seranco), 32 months from 2026
LA_ELIPA_SPLIT = {2026: 0.25, 2027: 0.40, 2028: 0.35}   # A: spend profile over the 32-month build
GRID_PREP_YEARS = 2               # A: grid reinforcement is paid in the 2 years BEFORE a depot's load first exceeds its connection
                                  #    (brief: "infrastructure enabling works may need to precede conversion_year")
# --- Feasibility of 100% (Section 7b) ---
GRID_LEAD_YEARS = 4               # A: decision-to-energisation time for a new/reinforced depot connection (sensitivity 3–5);
                                  #    works decided in 2026 → reinforced connection available from 2026 + 4 = 2030
FIRST_FREE_TENDER_YEAR = 2028     # A: deliveries in 2026–2027 are fixed by the contracted orders; a new tender (≈18–24 months) delivers from 2028
YEARS = list(range(2026, 2036))

# ## 2. Inputs: baseline fleet, km and the S1 line sequence


fl = pd.read_csv(FLEET_FILE, dtype=str).apply(lambda c: c.str.strip())
fl["ini"] = pd.to_datetime(fl.dateIni, errors="coerce")
fl["end"] = pd.to_datetime(fl.dateEnd.where(~fl.dateEnd.str.startswith("9999")), errors="coerce")
fl = fl.drop_duplicates("vehicleId", keep="last")
TECH = {"EL": "BEV", "H": "H2", "GN": "CNG"}
fl["tech"] = fl.fuelType.map(TECH).fillna("Other")
fl["size"] = np.where(fl.typeCapacity.str.zfill(2) == "02", "Articulated", "Standard")   # typeCapacity 02 = 18 m articulated
base = fl[(fl.ini <= BASELINE_DATE) & (fl.end.isna() | (fl.end > BASELINE_DATE))].copy()
base["entry_year"] = base.ini.dt.year
print("Baseline 31-Dec-2025 (fleet history):"); print(pd.crosstab(base.tech, base["size"], margins=True).to_string())
assert len(base) == 2210 and (base.tech == "BEV").sum() == 452 and (base.tech == "H2").sum() == 10, "baseline must be 2,210 = 452 BEV + 10 H2 + 1,748 CNG"
intake = fl[fl.ini.dt.year.between(2016, 2025)].groupby(fl.ini.dt.year).size()
DELIVERY_CAP = int(intake.max())   # D: highest number of new buses EMT has taken in one year (2016–2025, fleet history)
print(f"New buses per year 2016–2025 (all technologies): {intake.to_dict()} → max {DELIVERY_CAP} ({int(intake.idxmax())})")
OBS_2026_EXITS = set(base.loc[base.end.dt.year == 2026, "vehicleId"])   # V: exits already recorded in 2026 (to Sept)
print(f"Retirements already recorded in 2026: {len(OBS_2026_EXITS)} ({base.loc[base.vehicleId.isin(OBS_2026_EXITS), 'tech'].value_counts().to_dict()})")

f2 = pd.read_csv(F2_FILE, dtype={"line_id": str}); f3 = pd.read_csv(F3_FILE)
DAILY_KM = f2.daily_km.sum(); ANNUAL_KM = DAILY_KM * SERVICE_DAYS
ART_KM_SHARE = f2.loc[f2.bus_type == "Articulated", "daily_km"].sum() / DAILY_KM
print(f"Service km: {DAILY_KM:,.0f} km/day × {SERVICE_DAYS} = {ANNUAL_KM/1e6:.1f} M km/year | articulated share {ART_KM_SHARE:.2%}")
H2_LINES = {"145"}   # V: line 145 runs the 10 hydrogen buses
cum = f2.groupby("electrification_year").peak_buses.sum().sort_index().cumsum() / f2.peak_buses.sum()
S1_ZE_SHARE = {y: float(cum[cum.index <= y].iloc[-1]) if y < 2030 else 1.0 for y in YEARS}
print("S1 zero-emission share of fleet at year-end (from File 2):", {y: round(v, 3) for y, v in S1_ZE_SHARE.items()})

# grid deficit at depots whose managed power exceeds their connection (File 3)
deficit = (f3.peak_mw_managed - f3.connection_mw_estimate).clip(lower=0)
GRID_MW = float(deficit.sum())
f2["managed_mw"] = f2.peak_buses * f2.energy_kwh_bus_day / 1000 / (7 * CHG_EFF)   # same standard formula as File 3 peak_mw_managed
CONN = f3.set_index("depot_name").connection_mw_estimate
MANAGED = f3.set_index("depot_name").peak_mw_managed
DEFICIT = deficit.set_axis(f3.depot_name)
print("Connection deficit by depot (MW):", dict(zip(f3.depot_name, deficit.round(2))), f"→ total {GRID_MW:.1f} MW")

# ## 3. Vehicle-by-vehicle trajectory
# Each year, in this order:
# 1. **Natural retirements:** buses reaching 15 years (in 2026 the retirements already recorded in the fleet file are used instead).
# 2. **Contracted deliveries** (both scenarios): 30 standard BEV in 2026; 60 standard + 30 articulated BEV in 2027. Articulated BEV replace the oldest articulated CNG buses like for like.
# 3. **Scenario rule:**
#    * **S0, plan-based continuation:** from 2028, BEV purchases = max(76 per year, buses needed to replace retirements and keep 2,210). If the 76 exceed what is needed, the oldest CNG buses are retired early so the fleet stays at 2,210. EMT no longer buys CNG, so every replacement is BEV.
#    * **S1, 100% by 2030:** CNG buses (oldest first) are retired so the zero-emission share follows the File 2 line sequence and reaches 100% at the end of 2030; every retired bus is replaced by a BEV of the same size.
# 4. The 10 hydrogen buses (2025) stay in service throughout.


def run(scenario, life=LIFE_YEARS, pace=S0_PACE, fleet_target=FLEET_TARGET):
    stock = base[["vehicleId", "tech", "size", "entry_year"]].copy()
    rows, log = [], []
    new_id = 0
    for y in YEARS:
        # 1. natural retirements
        if y == 2026:
            ret = stock.vehicleId.isin(OBS_2026_EXITS)
        else:
            ret = (y - stock.entry_year) >= life
        retired = stock[ret]; stock = stock[~ret]
        nat_ret = retired.groupby(["tech", "size"]).size().to_dict()
        early = 0
        buy = {"Standard": 0, "Articulated": 0}
        # 2. contracted deliveries (both scenarios)
        for size, n in CONTRACTED.get(y, {}).items():
            buy[size] += n
            if size == "Articulated" and n:     # like-for-like: replace oldest articulated CNG
                old = stock[(stock.tech == "CNG") & (stock["size"] == "Articulated")].nsmallest(n, "entry_year")
                stock = stock.drop(old.index); early += len(old)
        # 3. scenario rule
        target = fleet_target if y >= 2027 else len(stock) + sum(buy.values())
        if scenario == 0:
            need = max(target - len(stock) - sum(buy.values()), 0)
            extra = max(pace - sum(buy.values()), 0) if y >= 2028 else 0
            n_new = max(need, extra)
            surplus = len(stock) + sum(buy.values()) + n_new - target
            if surplus > 0:   # pace above need → retire oldest CNG so the fleet stays on target
                old = stock[stock.tech == "CNG"].nsmallest(surplus, "entry_year")
                stock = stock.drop(old.index); early += len(old)
            a = min(max(ART_TARGET - int(stock["size"].eq("Articulated").sum()) - buy["Articulated"], 0), n_new)
            buy["Articulated"] += a; buy["Standard"] += n_new - a
        else:
            ze_target = round(target * S1_ZE_SHARE[y])
            cng_target = target - ze_target
            cng_now = int((stock.tech == "CNG").sum())
            # buses bought so far this year are BEV; CNG must fall to cng_target
            if cng_now > cng_target:
                old = stock[stock.tech == "CNG"].sort_values(["entry_year"]).head(cng_now - cng_target)
                stock = stock.drop(old.index); early += len(old)
            need = max(target - len(stock) - sum(buy.values()), 0)
            a = min(max(ART_TARGET - int(stock["size"].eq("Articulated").sum()) - buy["Articulated"], 0), need)
            buy["Articulated"] += a; buy["Standard"] += need - a
        # add purchases (all BEV)
        for size, n in buy.items():
            if n:
                stock = pd.concat([stock, pd.DataFrame({"vehicleId": [f"N{scenario}{new_id + i}" for i in range(n)],
                                                        "tech": "BEV", "size": size, "entry_year": y})], ignore_index=True)
                new_id += n
        cnt = stock.tech.value_counts()
        rows.append({"year": y, "scenario": scenario, "fleet_total": len(stock), "n_bev": int(cnt.get("BEV", 0)),
                     "n_h2": int(cnt.get("H2", 0)), "n_cng": int(cnt.get("CNG", 0)),
                     "art_bev": int(((stock.tech == "BEV") & (stock["size"] == "Articulated")).sum()),
                     "art_cng": int(((stock.tech == "CNG") & (stock["size"] == "Articulated")).sum()),
                     "buy_std": buy["Standard"], "buy_art": buy["Articulated"],
                     "retired_natural": len(retired), "retired_early": early})
    return pd.DataFrame(rows)

traj = pd.concat([run(0), run(1)], ignore_index=True)
print(traj.to_string(index=False))

# ## 4. Service km by technology, energy, CNG and CO2
# Annual service km = File 2 km × 365 (brief 4.5), constant over 2026–2035.
# * **S1:** km follow File 2: a line's km are electric from its `electrification_year`; line 145 is hydrogen; articulated km come from lines 27 and 34.
# * **S0:** no line-level plan exists, so km are allocated in proportion to the fleet of each technology, separately for standard and articulated buses (the brief's accepted default, declared as assumption A).
# 
# electricity_mwh = BEV km × kWh/km / 0.90 (grid input) · cng_t = CNG km × kg/km · co2_t = CNG × 2.730 + electricity × 0.1084 (hydrogen = 0 tailpipe; upstream H2 not included).


def km_split(r):
    """Return annual km by (tech, size) for one trajectory row."""
    if r.scenario == 1:
        ze = f2.electrification_year <= r.year
        k = {}
        for t, mask in [("H2", f2.line_id.isin(H2_LINES)), ("BEV", ze & ~f2.line_id.isin(H2_LINES)), ("CNG", ~ze & ~f2.line_id.isin(H2_LINES))]:
            for s in ["Standard", "Articulated"]:
                k[(t, s)] = f2.loc[mask & (f2.bus_type == s), "daily_km"].sum() * SERVICE_DAYS
        return k
    art_total, std_total = ANNUAL_KM * ART_KM_SHARE, ANNUAL_KM * (1 - ART_KM_SHARE)
    n_art = r.art_bev + r.art_cng; n_std = r.fleet_total - n_art
    return {("BEV", "Articulated"): art_total * r.art_bev / n_art, ("CNG", "Articulated"): art_total * r.art_cng / n_art,
            ("BEV", "Standard"): std_total * (r.n_bev - r.art_bev) / n_std, ("CNG", "Standard"): std_total * (r.n_cng - r.art_cng) / n_std,
            ("H2", "Standard"): std_total * r.n_h2 / n_std, ("H2", "Articulated"): 0.0}

def energy_co2(k):
    elec = sum(k[("BEV", s)] * KWH_KM[s] for s in KWH_KM) / CHG_EFF / 1000          # MWh grid input
    cng = sum(k[("CNG", s)] * CNG_KG_KM[s] for s in CNG_KG_KM) / 1000               # tonnes
    return elec, cng, cng * CNG_CO2_KG_PER_KG + elec * GRID_T_PER_MWH

out = []
for r in traj.itertuples():
    k = km_split(r); elec, cng, co2 = energy_co2(k)
    out.append({"electricity_mwh": elec, "battery_mwh": elec * CHG_EFF, "cng_t": cng, "co2_t": co2,
                "km_bev_std": k[("BEV", "Standard")], "km_bev_art": k[("BEV", "Articulated")],
                "km_cng_std": k[("CNG", "Standard")], "km_cng_art": k[("CNG", "Articulated")],
                "km_h2": k[("H2", "Standard")] + k[("H2", "Articulated")],
                "km_bev_share": (k[("BEV", "Standard")] + k[("BEV", "Articulated")]) / ANNUAL_KM})
traj = pd.concat([traj, pd.DataFrame(out)], axis=1)

# Counterfactual: same fleet size and km, zero-emission share of fleet and km held at 31-Dec-2025, same factors.
# Each scenario's counterfactual uses its own km-allocation rule applied to the 2025 situation.
base_row = pd.Series({"scenario": 0, "year": 2025, "fleet_total": len(base), "n_bev": 452, "n_h2": 10, "n_cng": 1748,
                      "art_bev": 0, "art_cng": int(((base.tech == "CNG") & (base["size"] == "Articulated")).sum())})
CF = {}
for s in [0, 1]:
    b = base_row.copy(); b["scenario"] = s
    CF[s] = energy_co2(km_split(b))[2]
traj["co2_avoided_t"] = traj.apply(lambda r: CF[r.scenario] - r.co2_t, axis=1)
print({s: f"{v:,.0f} t CO2/yr" for s, v in CF.items()}, "← counterfactual (2025 ZE share held)")

# ## 5. Capex (constant 2025 €, excl. VAT, undiscounted)
# * **Buses:** every bus purchased × €615k standard / €800k articulated (brief 4.5). All purchases are BEV.
# * **Charging points:** one charging position per *active* electric bus (brief 4.5 nominal assumption; active = 1,994/2,210 of the fleet). New points × €0.10M, derived from EMT's own projects (Carabanchel phase 3: €11.3M for 118 points; Sanchinarro: €12.58M for 114). The committed Sanchinarro works (114 points, €12.58M) are booked in 2026 in both scenarios.
# * **Grid reinforcement, timed per depot:** for each depot whose File 3 managed peak exceeds its connection, the deficit (managed MW − connection MW) × €0.5M/MW (A) is paid in the **2 years before** the year its electric load first exceeds the connection. That year comes from the scenario itself:
#   * **S1:** cumulative managed MW of the depot's lines electrified by that year (File 2 `electrification_year`, same formula as File 3).
#   * **S0:** no line plan, so each depot's load = its full managed MW × the scenario's BEV share of km (declared assumption).
#   If the trigger year is 2026–2027, the spend is squeezed into the years left (from 2026): that is a timing risk, diagnosed in Section 7b.
# * **Depot civil works:** La Elipa rebuild €112.1M (contract awarded 2026, 32 months), both scenarios.


def depot_trigger_years(s):
    """Year in which each deficit depot's electric load first exceeds its connection, for scenario s."""
    out = {}
    t = traj[traj.scenario == s].set_index("year")
    for d in DEFICIT[DEFICIT > 0].index:
        for y in YEARS:
            load = (f2.loc[(f2.depot_name == d) & (f2.electrification_year <= y), "managed_mw"].sum() if s == 1
                    else MANAGED[d] * t.loc[y, "km_bev_share"])
            if load > CONN[d]:
                out[d] = y; break
    return out

def grid_spend(s, prep=GRID_PREP_YEARS, eur_mw=GRID_EUR_PER_MW_M):
    spend = {y: 0.0 for y in YEARS}
    for d, y in depot_trigger_years(s).items():
        yrs = [x for x in range(y - prep, y) if x >= YEARS[0]] or [YEARS[0]]
        for x in yrs: spend[x] += DEFICIT[d] * eur_mw / len(yrs)
    return spend

TRIGGER = {s: depot_trigger_years(s) for s in [0, 1]}
GRID_SPEND = {s: grid_spend(s) for s in [0, 1]}
for s in [0, 1]:
    print(f"S{s}: year each deficit depot's load first exceeds its connection:", TRIGGER[s] or "none by 2035",
          "| grid spend by year (M€):", {y: round(v, 2) for y, v in GRID_SPEND[s].items() if v})

def capex(df):
    df = df.sort_values("year").copy()
    s = int(df.scenario.iat[0])
    pts_prev, rows = POINTS_2025, []
    need_all = [math.ceil(b * ACTIVE_RATIO) for b in df.n_bev]
    for (_, r), need in zip(df.iterrows(), need_all):
        bus = r.buy_std * BUS_PRICE_MEUR["Standard"] + r.buy_art * BUS_PRICE_MEUR["Articulated"]
        committed = SANCHINARRO_2026[1] if r.year == 2026 else 0.0
        pts_now = max(pts_prev + (SANCHINARRO_2026[0] if r.year == 2026 else 0), need)
        new_pts = pts_now - pts_prev - (SANCHINARRO_2026[0] if r.year == 2026 else 0)
        chg = committed + new_pts * EUR_PER_POINT_M
        grid = GRID_SPEND[s][r.year]
        depot = LA_ELIPA_MEUR * LA_ELIPA_SPLIT.get(r.year, 0)
        rows.append({"capex_bus": bus, "capex_chargers": chg, "capex_grid": grid, "capex_depot": depot,
                     "points": pts_now, "capex_meur": bus + chg + grid + depot})
        pts_prev = pts_now
    return pd.concat([df.reset_index(drop=True), pd.DataFrame(rows)], axis=1)

traj = pd.concat([capex(traj[traj.scenario == 0]), capex(traj[traj.scenario == 1])], ignore_index=True)
cap = traj.groupby("scenario")[["capex_bus", "capex_chargers", "capex_grid", "capex_depot", "capex_meur"]].sum().round(1)
print("Capex 2026–2035 by component (M€):"); print(cap.to_string())

# ## 6. File_4.csv: write, read back, print structure and the mandatory checks


F4_COLS = ["year", "scenario", "fleet_total", "n_bev", "n_h2", "n_cng", "ze_share_pct", "electricity_mwh", "cng_t", "co2_t", "co2_avoided_t", "capex_meur"]
traj["ze_share_pct"] = (100 * (traj.n_bev + traj.n_h2) / traj.fleet_total).round(1)
f4 = traj[F4_COLS].copy()
for c in ["electricity_mwh", "cng_t", "co2_t", "co2_avoided_t"]: f4[c] = f4[c].round(1)
f4["capex_meur"] = f4.capex_meur.round(2)
os.makedirs("outputs", exist_ok=True); f4.to_csv("outputs/File_4.csv", index=False, encoding="utf-8")
traj.round(3).to_csv("outputs/file4_full_model.csv", index=False)

r = pd.read_csv("outputs/File_4.csv")
print(f"===== File_4.csv: {r.shape[0]} rows × {r.shape[1]} cols ====="); print(r.dtypes.to_string()); print(r.head(10).to_string(index=False))
checks = {
    "exactly 20 rows (2026–2035 × S0, S1)": len(r) == 20 and set(r.year) == set(YEARS) and set(r.scenario) == {0, 1},
    "n_bev + n_h2 + n_cng = fleet_total": (r.n_bev + r.n_h2 + r.n_cng == r.fleet_total).all(),
    "ze_share_pct = 100·(n_bev+n_h2)/fleet_total (1 dp)": np.allclose(r.ze_share_pct, (100 * (r.n_bev + r.n_h2) / r.fleet_total).round(1)),
    "S1 2030–2035: ze_share_pct = 100 and n_cng = 0": ((r[(r.scenario == 1) & (r.year >= 2030)].ze_share_pct == 100) & (r[(r.scenario == 1) & (r.year >= 2030)].n_cng == 0)).all(),
    "both scenarios start from the 2,210 baseline (2025 printed above)": len(base) == 2210,
    "no missing values": r.notna().all().all(),
}
for k, v in checks.items(): print(("PASS  " if v else "FAIL  ") + k)
print("Baseline used for both scenarios (31-Dec-2025): fleet 2,210 = 452 BEV + 10 H2 + 1,748 CNG → ZE 462 (20.9%) = File 1 Madrid fleet_total / ze_fleet")

# ## 6b. Required disclosures (brief, File 4 section)
# 1. Service-day annualisation · 2. battery energy vs grid-input energy · 3. service km by technology and Standard/Articulated mix · 4. annual purchases and retirements behind `fleet_total` and `capex_meur` · 5. how the CO2 figures relate to File 2.


print(f"1. Annualisation: {DAILY_KM:,.2f} km per reference weekday (File 2) × {SERVICE_DAYS} equivalent service days = {ANNUAL_KM/1e6:.2f} M km/year, constant 2026–2035.")
print(f"2. Energy: battery energy = km × kWh/km (1.30 std, 1.85 art); grid input = battery ÷ {CHG_EFF}. File_4 electricity_mwh is GRID INPUT.")
print(f"3. Standard/Articulated service-km mix: {1-ART_KM_SHARE:.2%} / {ART_KM_SHARE:.2%} (File 2 bus_type; articulated = lines 27 and 34), same in every year.")
disc = traj.assign(**{"BEV std Mkm": traj.km_bev_std / 1e6, "BEV art Mkm": traj.km_bev_art / 1e6, "H2 Mkm": traj.km_h2 / 1e6,
                      "CNG std Mkm": traj.km_cng_std / 1e6, "CNG art Mkm": traj.km_cng_art / 1e6,
                      "battery MWh": traj.battery_mwh, "grid MWh": traj.electricity_mwh,
                      "bought std": traj.buy_std, "bought art": traj.buy_art,
                      "retired (age)": traj.retired_natural, "retired early": traj.retired_early})
cols = ["scenario", "year", "BEV std Mkm", "BEV art Mkm", "H2 Mkm", "CNG std Mkm", "CNG art Mkm", "battery MWh", "grid MWh",
        "bought std", "bought art", "retired (age)", "retired early", "fleet_total"]
print("3–4. Service km by technology and size, energy, purchases and retirements:")
print(disc[cols].round(2).to_string(index=False))
disc[cols].round(3).to_csv("outputs/file4_disclosures.csv", index=False)
chk = traj.sort_values(["scenario", "year"]).copy()
chk["prev"] = chk.groupby("scenario").fleet_total.shift().fillna(len(base))
ok = (chk.prev + chk.buy_std + chk.buy_art - chk.retired_natural - chk.retired_early == chk.fleet_total).all()
print(("PASS  " if ok else "FAIL  ") + "fleet_total(y) = fleet_total(y−1) + purchases − retirements (purchases are not inferred from fleet change)")

all_cng = energy_co2({("BEV", "Standard"): 0, ("BEV", "Articulated"): 0, ("H2", "Standard"): 0, ("H2", "Articulated"): 0,
                      ("CNG", "Standard"): ANNUAL_KM * (1 - ART_KM_SHARE), ("CNG", "Articulated"): ANNUAL_KM * ART_KM_SHARE})[2]
s1_2030 = traj[(traj.scenario == 1) & (traj.year == 2030)].iloc[0]
print(f"""5. CO2 reconciliation with File 2:
   File 2 co2_avoided_t_year (sum)            = {f2.co2_avoided_t_year.sum():,.0f} t  → every line vs running it on CNG (all-CNG reference)
   all-CNG CO2 − File 4 S1 2030 CO2           = {all_cng - s1_2030.co2_t:,.0f} t  (difference = line 145, hydrogen in File 4 instead of BEV)
   File 4 S1 2030 co2_avoided_t               = {s1_2030.co2_avoided_t:,.0f} t  → vs the 2025 zero-emission share held (brief counterfactual)
   The gap ({f2.co2_avoided_t_year.sum() - s1_2030.co2_avoided_t:,.0f} t) is the CO2 already avoided by the 462 zero-emission buses of 2025, which File 4 does not count again.""")

# ## 7. Sensitivities (supplementary; File_4.csv keeps the mandatory settings)
# * **Annualisation:** real 2025 km (101.9 M, Carta de Servicios 2026) instead of 365 × reference weekday
# * **CNG useful life** 12 instead of 15 years (S0 pace)
# * **Infrastructure costs:** grid €0.25M / €1.0M per MW; charging point €0.08M / €0.12M


sens = []
REAL_KM = 101_903_622.74   # V: km driven in 2025 (Carta de Servicios 2026, datos 31/12/2025)
k_ratio = REAL_KM / ANNUAL_KM
for s in [0, 1]:
    t = traj[traj.scenario == s]
    sens.append({"case": "base", "scenario": s, "ZE% 2030": t.loc[t.year == 2030, "ze_share_pct"].iat[0], "ZE% 2035": t.loc[t.year == 2035, "ze_share_pct"].iat[0],
                 "CO2 2035 kt": t.loc[t.year == 2035, "co2_t"].iat[0] / 1e3, "CO2 avoided 26–35 kt": t.co2_avoided_t.sum() / 1e3, "capex M€": t.capex_meur.sum()})
    sens.append({"case": "real 2025 km (101.9 M)", "scenario": s, "ZE% 2030": sens[-1]["ZE% 2030"], "ZE% 2035": sens[-1]["ZE% 2035"],
                 "CO2 2035 kt": sens[-1]["CO2 2035 kt"] * k_ratio, "CO2 avoided 26–35 kt": sens[-1]["CO2 avoided 26–35 kt"] * k_ratio, "capex M€": sens[-1]["capex M€"]})
alt = run(0, life=12); alt["ze_share_pct"] = 100 * (alt.n_bev + alt.n_h2) / alt.fleet_total
sens.append({"case": "CNG life 12 years", "scenario": 0, "ZE% 2030": alt.loc[alt.year == 2030, "ze_share_pct"].iat[0].round(1), "ZE% 2035": alt.loc[alt.year == 2035, "ze_share_pct"].iat[0].round(1)})
for g, p in [(0.25, 0.08), (1.0, 0.12)]:
    for s in [0, 1]:
        t = traj[traj.scenario == s]
        c = t.capex_bus.sum() + t.capex_depot.sum() + SANCHINARRO_2026[1] + (t.capex_chargers.sum() - SANCHINARRO_2026[1]) * p / EUR_PER_POINT_M + t.capex_grid.sum() * g / GRID_EUR_PER_MW_M
        sens.append({"case": f"grid €{g}M/MW, point €{p}M", "scenario": s, "capex M€": c})
print(pd.DataFrame(sens).round(1).to_string(index=False))

# S0: when would 100% be reached at the S0 pace?
ze0 = traj[traj.scenario == 0].set_index("year").ze_share_pct
print(f"\nS0 reaches {ze0.loc[2030]:.1f}% in 2030 and {ze0.loc[2035]:.1f}% in 2035 (Madrid's official target: 100% in 2033)")
print("S1 needs BEV purchases of", traj[traj.scenario == 1].set_index("year")[["buy_std", "buy_art"]].sum(axis=1).to_dict(),
      "| contracted: 30 (2026), 90 (2027) → the 2026–2027 S1 steps are not covered by existing orders")

# ## 7b. Is 100% by 2030 feasible? Earliest credible year
# S1 is kept in File 4 as the brief requires. This section tests it against the two hard constraints and finds the earliest year a 100% zero-emission fleet is credible:
# * **Bus deliveries:** 2026–2027 are fixed by the contracted orders (30 and 90 BEV). From 2028 EMT can take at most `DELIVERY_CAP` new buses a year, the highest annual intake in its own fleet history (D). Those deliveries must also replace zero-emission buses reaching 15 years.
# * **Depot grid:** a depot whose File 3 managed peak exceeds its connection can only host the buses its current connection supports until the reinforcement is energised, `GRID_LEAD_YEARS` after a 2026 decision (A).
# * **Investment:** peak annual capex, compared with S0 (reported, not used as a hard limit).


def earliest_year(cap=None, lead=GRID_LEAD_YEARS, horizon=2040):
    cap = cap or DELIVERY_CAP
    ze = int(base.tech.isin(["BEV", "H2"]).sum())
    ze_entry = base.loc[base.tech.isin(["BEV", "H2"]), "entry_year"].value_counts().to_dict()
    mw_per_bus = (MANAGED / f3.set_index("depot_name").buses_assigned)
    path = {}
    for y in range(2026, horizon + 1):
        ze_out = ze_entry.get(y - LIFE_YEARS, 0)
        new = sum(CONTRACTED.get(y, {}).values()) if y < FIRST_FREE_TENDER_YEAR else cap
        new_ze_entry = new
        ze = min(ze - ze_out + new, FLEET_TARGET)
        ze_entry[y] = ze_entry.get(y, 0) + new_ze_entry
        grid_ok = 2026 + lead
        peak_allowed = sum(f3.set_index("depot_name").buses_assigned[d] if (DEFICIT[d] == 0 or y >= grid_ok)
                           else math.floor(CONN[d] / mw_per_bus[d]) for d in f3.depot_name)
        grid_cap_fleet = min(round(peak_allowed / ACTIVE_RATIO), FLEET_TARGET)
        path[y] = (ze, grid_cap_fleet, min(ze, grid_cap_fleet))
        if min(ze, grid_cap_fleet) >= FLEET_TARGET:
            return y, path
    return None, path

EARLIEST, path = earliest_year()
fe = pd.DataFrame(path, index=["ZE buses deliverable", "ZE buses the grid can host", "credible ZE fleet"]).T
fe["credible ZE %"] = (100 * fe["credible ZE fleet"] / FLEET_TARGET).round(1)
s1t = traj[traj.scenario == 1].set_index("year")
fe = fe.join((s1t.n_bev + s1t.n_h2).rename("S1 requires"))
print(fe.to_string())
print(f"\nS1 needs {s1t[['buy_std','buy_art']].sum(axis=1).loc[2028:2030].to_dict()} new BEV in 2028–2030 vs a delivery cap of {DELIVERY_CAP}/yr; "
      f"in 2026–2027 it needs {s1t[['buy_std','buy_art']].sum(axis=1).loc[2026:2027].to_dict()} vs 30 / 90 contracted.")
late = {d: y for d, y in TRIGGER[1].items() if y < 2026 + GRID_LEAD_YEARS}
print(f"Depots whose S1 load exceeds the connection before a reinforcement decided in 2026 can be energised ({2026 + GRID_LEAD_YEARS}): {late or 'none'}")
inv = traj.groupby(["scenario", "year"]).capex_meur.sum().unstack(0)
print(f"Peak annual capex: S0 {inv[0].max():.0f} M€ ({inv[0].idxmax()}), S1 {inv[1].max():.0f} M€ ({inv[1].idxmax()}); S1 2026–2030 total {inv.loc[2026:2030, 1].sum():.0f} M€ vs S0 {inv.loc[2026:2030, 0].sum():.0f} M€")
print(f"\n>>> Earliest credible year for 100% zero-emission: {EARLIEST} (delivery cap {DELIVERY_CAP}/yr from 2028, grid works energised {2026 + GRID_LEAD_YEARS}).")

sens_fe = []
for cap in [DELIVERY_CAP, 450, 550]:
    for lead in [3, 4, 5]:
        sens_fe.append({"delivery cap / yr": cap, "grid lead (years)": lead, "earliest 100% year": earliest_year(cap, lead)[0]})
print("Sensitivity of the earliest credible year:"); print(pd.DataFrame(sens_fe).pivot(index="delivery cap / yr", columns="grid lead (years)", values="earliest 100% year").to_string())
print("""What would bring 100% closer to 2030: (1) a framework contract for ~450–550 BEV/yr from 2028 (tendered in 2026);
(2) grid reinforcement at the Critical depots (Fuencarral, Entrevías, Sanchinarro) decided in 2026 with fast-track connection;
(3) meanwhile, managed/staggered charging and opportunity charging to stretch existing connections.""")

# ## 8. View (iv): the two scenarios compared (static output for the report)


import matplotlib.pyplot as plt
fig, ax = plt.subplots(1, 3, figsize=(17, 4.6))
for s, c, lab in [(0, "#7f8c8d", "S0 plan-based"), (1, "#1a9850", "S1 100% by 2030")]:
    t = traj[traj.scenario == s]
    ax[0].plot(t.year, t.ze_share_pct, marker="o", color=c, label=lab)
    ax[1].plot(t.year, t.co2_t / 1e3, marker="o", color=c, label=lab)
    ax[2].bar(t.year + (-0.2 if s == 0 else 0.2), t.capex_meur, width=0.4, color=c, label=lab)
ax[0].axhline(100, ls=":", c="k"); ax[0].axvline(2033, ls="--", c="#d7301f"); ax[0].text(2033.1, 8, "official target 2033", color="#d7301f", fontsize=8)
ax[0].set_title("Zero-emission share of fleet (%)"); ax[1].set_title("CO2 (kt/year)"); ax[2].set_title("Capex (M€, 2025 €)")
for a in ax: a.legend(fontsize=8); a.grid(alpha=.3)
plt.tight_layout(); plt.savefig("outputs/view_iv_scenarios.png", dpi=150, bbox_inches="tight"); plt.show()

# ## 9. Assumptions register (File 4)


reg = pd.DataFrame([
    ["Baseline 31-Dec-2025", "2,210 = 452 BEV + 10 H2 + 1,748 CNG", "D", "EMT fleet history; Carta de Servicios 2026 (2,210)", "Start of both scenarios", "—"],
    ["Annualisation", "File 2 km × 365", "V", "Brief 4.5", "Energy, CNG, CO2", "Real 2025 km 101.9 M"],
    ["Fleet size", "2,210 from 2027 (2026: observed exits + 30 deliveries)", "A", "1,994 peak + 9.8% reserve", "Purchases, capex", "—"],
    ["Useful life", f"{LIFE_YEARS} years", "D", "Median age of CNG exits in 2026 = 14.9 y", "Retirements", "12 years"],
    ["Contracted deliveries", "30 std (2026); 60 std + 30 art (2027)", "V", "EMT 2025 tender for 120 BEV (TED 809938-2025)", "Both scenarios", "—"],
    ["S0 pace", f"max({S0_PACE}/yr, replacement need), all BEV", "D/V", "(462−81)/5 = 76.2; no new CNG since 2023", "S0 fleet", "—"],
    ["S1 path", "ZE share follows File 2 cumulative peak buses; 100% end-2030", "D", "File 2 electrification_year", "S1 fleet and km", "—"],
    ["Hydrogen", "10 buses kept, line 145", "A", "Delivered 2025", "km, CO2", "—"],
    ["Articulated fleet", "85 kept; replaced by articulated BEV", "A", "Fleet file typeCapacity 02", "Bus capex, energy", "—"],
    ["km allocation S0", "proportional to fleet by size class", "A", "Brief default", "Energy, CO2", "—"],
    ["Charging point cost", f"€{EUR_PER_POINT_M}M per point", "D", "Carabanchel €11.3M/118; Sanchinarro €12.58M/114", "Capex", "€0.08–0.12M"],
    ["Grid reinforcement", f"€{GRID_EUR_PER_MW_M}M/MW × {GRID_MW:.1f} MW deficit, paid in the {GRID_PREP_YEARS} years before each depot's load exceeds its connection", "A", "File 3 Critical depots; S1 trigger from File 2 years, S0 from BEV km share", "Capex timing", "€0.25–1.0M/MW"],
    ["Delivery cap (feasibility)", f"{DELIVERY_CAP} new buses/yr from {FIRST_FREE_TENDER_YEAR}", "D", "Highest annual intake 2016–2025 in fleet history", "Earliest 100% year", "450 / 550"],
    ["Grid lead time (feasibility)", f"{GRID_LEAD_YEARS} years from a 2026 decision", "A", "Typical substation/connection reinforcement time", "Earliest 100% year", "3 / 5 years"],
    ["Energy reported", "electricity_mwh = grid input (battery ÷ 0.90)", "V", "Brief 4.5", "Energy, CO2", "battery energy in file4_disclosures.csv"],
    ["km mix", f"Standard {1-ART_KM_SHARE:.1%} / Articulated {ART_KM_SHARE:.1%}", "D", "File 2 bus_type", "Energy, CNG", "—"],
    ["CO2 avoided reference", "2025 ZE share held (File 4) vs all-CNG (File 2)", "V", "Brief definitions", "CO2 avoided", "reconciled in Section 6b"],
    ["La Elipa rebuild", "€112.1M over 2026–2028", "V/A", "OHLA–Seranco contract, 32 months", "Capex", "—"],
    ["CO2 boundary", "tank-to-wheel CNG + grid generation; H2 = 0 (upstream excluded)", "V", "MITECO, REE 2025", "CO2", "—"],
], columns=["variable", "value", "class", "evidence", "impact", "sensitivity"])
reg.to_csv("outputs/assumptions_register_file4.csv", index=False); print(reg.to_string(index=False))
