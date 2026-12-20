# Generated from: File_2&3_EMT_Objective1_line_depot_model.ipynb
# Converted at: 2026-12-20T13:35:11.593Z
# Next step (optional): refactor into modules & generate tests with RunCell
# Quick start: pip install runcell

# # EMT Madrid: line and depot electrification model (Objective 1)
# **Produces:** `File_2.csv` (line plan), `File_3.csv` (depot plan), map views (i) and (ii), and the line–depot–fleet reconciliation (Deliverable 1).
# 
# **How to run (Colab):** 1) Upload the GTFS `.txt` files and the CSVs into `data/` (no zip needed; names are detected automatically, Section 1). 2) Set `REFERENCE_DATE`. 3) *Runtime → Run all*. 4) Download the notebook with outputs (*File → Download → .ipynb*). The jury doesn't run code, so every step prints a visible check.
# 
# **Provenance labels** (brief §4.6) used in comments and in the assumptions register:
# **V** = verified from a cited source · **D** = derived from source data · **P** = proxy · **A** = assumption.
# 
# Set `SYNTHETIC_DEMO = True` to run the whole pipeline on a small made-up network. It's only for checking the code. Never submit outputs made from it.


# !pip -q install folium geopy   # Colab usually has both; uncomment if import fails
import os, io, re, zipfile, math, json, warnings
from datetime import datetime, timedelta
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
warnings.filterwarnings("ignore")
pd.set_option("display.width", 200); pd.set_option("display.max_columns", 40)
print("pandas", pd.__version__)

# ## 0. Configuration
# Everything a reviewer may want to change is in this cell. Fixed parameters come from brief §4.5 and **must not be changed** for the mandatory CSVs. Test alternatives in Section 9 instead.


SYNTHETIC_DEMO = bool(int(os.environ.get("SYNTHETIC_DEMO", "0")))   # False for the real run

# --- Reference day (brief §2): Tue/Wed, working day, outside Christmas/Easter/summer, inside GTFS validity
REFERENCE_DATE = "2026-11-18"      # A: ordinary Wednesday inside the GTFS validity (6-Nov-2026 → 31-Dec-2027); 9–11 Nov avoided (holiday, Renfe strike, general strike 11-N)

DATA_DIR, OUT_DIR = "data", "outputs"
# Upload the files loose (no zip) into DATA_DIR. File names don't matter: they are found automatically (Section 1).
#   GTFS .txt files (routes.txt, trips.txt, stop_times.txt, stops.txt, shapes.txt, calendar.txt, calendar_dates.txt, …)
#        → in DATA_DIR itself or in DATA_DIR/gtfs/
#   Supply .csv  ("EMT. Autobuses disponibles…", e.g. 300596-47-emt-lineas-autobuses-tramos-csv.csv)
#   Fleet .csv   ("EMT. Histórico de flota de autobuses")
#   Calendar .csv (optional, "EMT. Calendario de operación de líneas de autobuses")
GTFS_DIR = f"{DATA_DIR}/gtfs"     # also searched: DATA_DIR itself
SUPPLY_FILE = FLEET_FILE = CALENDAR_FILE = None   # leave None for auto-detection, or give an exact path
os.makedirs(DATA_DIR, exist_ok=True); os.makedirs(OUT_DIR, exist_ok=True)

# --- Fixed parameters (brief §4.5) — V (brief)
KWH_KM   = {"Standard": 1.30, "Articulated": 1.85}   # battery kWh/km incl. HVAC
RANGE_KM = {"Standard": 300,  "Articulated": 240}    # effective daily range
CNG_KG_KM = {"Standard": 0.45, "Articulated": 0.65}
CHARGER_KW, WINDOW_H, CHG_EFF = 100, 7, 0.90
DAYS_PER_YEAR = 365

# --- Emission factors (cite in the report)
# CNG: MITECO, National GHG Inventory 2025 ed., Annex "Factores de emisión de CO2 y PCI": natural gas 56.03 kgCO2/GJ(PCI), PCI 48.72 GJ/t
#      → 56.03*48.72/1000 = 2.730 kg CO2 per kg CNG. Tank-to-wheel combustion CO2 only (no upstream methane leakage). D
CNG_CO2_KG_PER_KG = 56.03 * 48.72 / 1000
# Electricity: REE "Informe del Sistema Eléctrico 2025": 29.5 MtCO2eq from national generation; renewables 150,988 GWh = 55.5% of generation
#      → total ≈ 272,050 GWh → 29.5e6 / 272.05e6 MWh ≈ 0.108 tCO2eq/MWh. D. Replace with REE's published 2025 factor (REData) if it differs.
GRID_CO2_G_KWH = round(29.5e6 / (150_988 / 0.555), 1)   # t/GWh = g/kWh ≈ 108.4; held constant 2026–2035

# --- Baseline fleet 31-Dec-2025 published by EMT (cross-check for the fleet-history reconstruction) — V
PUBLISHED_BASELINE = {"BEV": 456, "H2": 10, "CNG": 1773}   # EMT 2025 annual accounts communication (Mar 2026); total 2,239
# Other published totals to reconcile in the report: Carta de Servicios 2026 → 2,210 buses at 31/12/2025; CRTM Dec-2025 → 2,215.

# --- Depots. Coordinates are P (approximate) priors; Section 6 refines them with OpenStreetMap geocoding when internet is available.
DEPOTS = pd.DataFrame([
    # name,        address (verify vs EMT 2025 recruitment syllabus),              lat,      lon,     capacity_P, status
    ["Carabanchel", "Centro de Operaciones EMT Carabanchel, Madrid",              40.3775, -3.7480, 531, "active"],
    ["Fuencarral",  "Calle de Mauricio Legendre 38, 28046 Madrid",                40.4790, -3.6830, 564, "active (closes for Madrid Nuevo Norte → Las Tablas)"],
    ["La Elipa",    "Avenida de las Trece Rosas, 28017 Madrid",                   40.4210, -3.6525, 318, "closed since Mar-2022; rebuild contract (OHLA–Seranco, 32 months) → future all-electric"],
    ["Entrevías",   "Avenida de Santa Catalina 11, 28053 Madrid",                 40.3800, -3.6720, 463, "active (hydrogen station)"],
    ["Sanchinarro", "Avenida de Niceto Alcalá Zamora 4, 28050 Madrid",            40.4985, -3.6610, 508, "active"],
], columns=["depot_name", "address", "latitude", "longitude", "capacity_buses", "status"])
# capacity_buses (P): EMT 2021 buses per depot (brief §4.2: 458/486/399/438) scaled to the 2025 fleet (×2,210/2,095) + 10% headroom;
# La Elipa = 318 planned bays (V, Ayto. Madrid). The 2021 figures are fleet counts, not physical capacity — hence the scaling.

# How La Elipa is treated in the mandatory File 3 (it is a full-BEV *end-state* screening case, not 2025 demand):
#   "future_open" → La Elipa reopens all-electric before full electrification and takes the lines nearest to it, up to 318 buses (base)
#   "closed"      → 2025 operating reality: its former lines stay at Fuencarral/Entrevías (sensitivity S-ALLOC-2)
LA_ELIPA_MODE = "future_open"
if LA_ELIPA_MODE == "closed":   # Fuencarral absorbed La Elipa's 315 buses in 2022 (V, Ayto. Madrid)
    DEPOTS.loc[DEPOTS.depot_name == "Fuencarral", "capacity_buses"] = 564 + 315

# --- Known line→depot evidence overrides (V/P). Applied before the geometric rule.
DEPOT_OVERRIDES = {
    "34": "Carabanchel",   # V: EMT tender, 30 articulated BEV for line 34 assigned to Carabanchel
    "145": "Entrevías",    # V: line 145 runs hydrogen buses; EMT's hydrogen station is at Entrevías
}
H2_LINES = {"145"}   # zero-emission lines that refuel with hydrogen (they do not need charging points)
# Optional prior from a public depot–line table (P, secondary source). Fill from the Wikipedia "Centros de operaciones" table if you choose to use it.
DEPOT_PRIOR = {
    "Entrevías": "8 10 14 19 24 37 45 54 56 57 58 59 62 63 71 78 85 100 102 103 111 113 136 141 142 143 144 145 148 152 156 180 310 E SE718 SE2 T31 T32 H1 N6 N7 N8 N9 N10 N11 N12 N13 N14 N25".split(),
}
USE_DEPOT_PRIOR = False   # base case = transparent geometric rule; prior is used as validation (Section 6)

# --- Bus type (V): lines whose evidenced service vehicle is an 18 m articulated bus.
#   27: EMT's articulated CNG series (MAN NG313F, 501–532) entered service on line 27 (Ayto. Madrid press note 05-10-2012)
#   34: the 30 articulated Solaris Urbino 18 BEV (tender 2025–26) are assigned to line 34 / Carabanchel (Ayto. Madrid 2026)
#   The fleet file (typeCapacity "02") gives the articulated stock; Section 7 checks it covers the peak of these lines.
#   Other articulated CNG buses rotate across lines without public line-level evidence → Standard (conservative for energy).
ARTICULATED_LINES = {"27", "34"}
ARTICULATED_CODE = "02"   # fleet-file typeCapacity code for 18 m articulated buses (D: only 18 m code with CNG units)

# --- Lines fully zero-emission at 31-Dec-2025 (V, line-level evidence required for electrification_year = 2025).
# EMT reported 45 all-BEV lines + line 145 (hydrogen) at end-2025. Lines not listed here get 2026 or later.
# Evidence, by year the line became 100% electric:
#   2008 M1, M2 · 2018 76 · 2020 1, 3, 001, 002, C03, M3 · 2021 33, 41, 50, 51, 81, 155 · 2022 6, 23, 46, 60, 75, G, 119, 247
#   2023 17, 31, 35, 138, E1, BR1 · 2024 18, 25, 36, 39, 47, 65, 86, 118 · 2025 55, 116, U, 101 (EMT/Ayto. Madrid, 24-03-2025: 40 lines)
#   + 22, 87, 108, 121, 158 later in 2025 (Ayto. Madrid Dec-2025: 45 lines) · 145 = hydrogen (ZE).
#   Codes not running in the GTFS on the reference date (e.g. discontinued M2) are reported and ignored.
ZE_LINES_2025 = set("""M1 M2 76 1 3 001 002 C03 M3 33 41 50 51 81 155 6 23 46 60 75 G 119 247 17 31 35 138 E1 BR1
18 25 36 39 47 65 86 118 55 116 U 101 22 87 108 121 158 145""".split())

# --- Reserve / maintenance ratio (A) for reconciling peak allocation to physical fleet
RESERVE_RATIO = None   # None → derive from data: 1 - sum(peak_buses)/baseline fleet

# --- Opportunity-charging screening (A): a line above range is "Opportunity" if the extra energy needed per bus
# can be recovered at termini with OPP_KW pantographs during layovers of OPP_DWELL_MIN, at OPP_UTIL usable share.
OPP_KW, OPP_DWELL_MIN, OPP_UTIL = 300, 5, 0.5

# --- Depot connection hypotheses (MW).
# Points at end-2025 (P, reconstructed from EMT releases: 313 points network-wide, 250 inverted pantographs):
POINTS_2025   = {"Carabanchel": 260, "Fuencarral": 23, "La Elipa": 0, "Entrevías": 10, "Sanchinarro": 20}
# Committed / planned works (V): Sanchinarro +114 pantographs (EUR 12.58 M, CEF); Carabanchel to 329 points; La Elipa 318 fast-charge bays
POINTS_PLANNED = {"Carabanchel": 329, "Fuencarral": 23, "La Elipa": 318, "Entrevías": 10, "Sanchinarro": 134}
# 2025 consistency rule: lines already battery-electric at end-2025 must sit at a depot that can charge them today.
# EMT ran 452 BEV on 313 points at end-2025 → 1.44 buses per point (D). A depot's 2025 BEV capacity = points × 1.44.
BEV_PER_POINT_2025 = round(452 / 313, 2)
BEV_CAP_2025 = {d: int(p * BEV_PER_POINT_2025) for d, p in POINTS_2025.items()}
KW_PER_POINT, DIVERSITY = 100, 0.6   # A: nameplate per point and the share of it the connection is sized for (sensitivity proxy)
# Base case = documented evidence where it exists, otherwise a proxy calibrated on EMT's own documented installation:
#   Sanchinarro: 8 MW main supply (+5 MW backup from another substation) for the 114-pantograph works → Evidenced (Ayto. Madrid 29-03-2026)
#   La Elipa: 40 MW substation in the approved all-electric depot design → Evidenced (planned; Ayto. Madrid 2019 plan modification)
#   Carabanchel phase 3: 2 transformers totalling 10 MVA serve 118 pantographs (Ayto. Madrid 18-03-2024) → 84.7 kVA per point.
#   That density × planned points × power factor 0.95 = Estimated MW for Carabanchel, Fuencarral and Entrevías.
MVA_PER_POINT, POWER_FACTOR = 10 / 118, 0.95
CONNECTION_EVIDENCE = {   # depot: (MW, "Evidenced" | "Estimated", note)
    "Sanchinarro": (8.0, "Evidenced", "8 MW main supply for 114 pantographs (backup 5 MW not counted)"),
    "La Elipa":    (40.0, "Evidenced", "40 MW substation in the approved design (planned, not yet built)"),
}
for _d in ["Carabanchel", "Fuencarral", "Entrevías"]:
    CONNECTION_EVIDENCE[_d] = (round(POINTS_PLANNED[_d] * MVA_PER_POINT * POWER_FACTOR, 2), "Estimated",
                               f"{POINTS_PLANNED[_d]} points × 84.7 kVA/point (Carabanchel phase-3 density) × pf 0.95")
CONNECTION_BASE = "evidence"         # "evidence" (base) | "planned" points proxy | "existing_2025" points proxy (sensitivities)
GRID_NODE_MW = {}                    # optional extra hypothesis: {depot: MW} read from i-DE / UFD / e-distribución node tables

# --- S1 delivery profile used to assign electrification_year (A; must reach 100% by 2030)
S1_SHARE_BY_YEAR = {2026: 0.10, 2027: 0.28, 2028: 0.50, 2029: 0.75, 2030: 1.00}   # cumulative share of non-ZE active buses converted
# Depot-by-depot sequence (A): convert one depot at a time so each depot runs one technology/maintenance regime (Paris approach,
# less disruptive). Order follows charging readiness: Carabanchel (329 points, Ready) → Sanchinarro (+114 pantographs, CEF-funded)
# → Entrevías (needs grid works) → Fuencarral (closes; lines move to Las Tablas) → La Elipa (rebuild, reopens ~2029).
DEPOT_SEQUENCE = ["Carabanchel", "Sanchinarro", "Entrevías", "Fuencarral", "La Elipa"]
DEPOT_EARLIEST_YEAR = {"La Elipa": 2029}   # V: rebuild awarded 2026, 32-month works

print(f"Reference date {REFERENCE_DATE} ({pd.Timestamp(REFERENCE_DATE).day_name()}) | CNG {CNG_CO2_KG_PER_KG:.3f} kgCO2/kg | grid {GRID_CO2_G_KWH} g/kWh")

# ## 1. Source data
# Download from the official landing pages (prefer these to deep links) and record the download date:
# * GTFS: https://datos.madrid.es → search "EMT GTFS"
# * Buses available per day, line and time band: https://datos.madrid.es → "EMT. Autobuses disponibles/oferta para cada día, línea y tramo horario" (the month of the reference date)
# * Fleet history: https://datos.madrid.es → "EMT. Histórico de flota de autobuses"
# * Operating calendar: https://datos.madrid.es → "EMT. Calendario de operación de líneas de autobuses"
# 
# **Upload, no zip:** in Colab's file pane (folder icon on the left) create `data/` and drag in all the GTFS `.txt` files plus the supply and fleet `.csv` files. You can also run the upload cell below.


UPLOAD_HERE = False   # True → opens a file picker in Colab and saves everything into data/
if UPLOAD_HERE:
    from google.colab import files
    for fn, content in files.upload().items():
        open(os.path.join(DATA_DIR, fn), "wb").write(content); print("saved", fn)

DOWNLOAD_LOG = {  # fill in: (url, download date, version/file name). Printed for the jury.
    "GTFS": ("https://datos.madrid.es (EMT. GTFS)", "YYYY-MM-DD", ""),
    "Supply": ("https://datos.gob.es/catalogo/l01280796-emt-autobuses-disponibles-oferta-para-cada-dia-linea-y-tramo-horario1", "2026-11-09", "2026busoferta.csv (Jan–Aug 2026)"),
    "Fleet history": ("https://datos.gob.es/es/catalogo/l01280796-emt-historico-de-flota-de-autobuses", "2026-11-09", "vehicles.csv"),
}

# Official GTFS download (reproducible extraction from the public source). Skipped if data/gtfs/ already has the files.
DOWNLOAD_GTFS = not SYNTHETIC_DEMO
GTFS_URL = ("https://datos.emtmadrid.es/dataset/9b23259a-4491-494b-9695-36a7709b2c12/resource/"
            "3cba2058-9833-422c-a704-bf992d31d2ee/download/gtfs_emt.zip")   # landing page: datos.gob.es → "EMT. GTFS"
if DOWNLOAD_GTFS and not os.path.exists(f"{GTFS_DIR}/stop_times.txt"):
    import urllib.request
    os.makedirs(GTFS_DIR, exist_ok=True)
    urllib.request.urlretrieve(GTFS_URL, f"{DATA_DIR}/gtfs_emt.zip")
    zipfile.ZipFile(f"{DATA_DIR}/gtfs_emt.zip").extractall(GTFS_DIR)
    print(f"Downloaded official GTFS ({os.path.getsize(f'{DATA_DIR}/gtfs_emt.zip')/1e6:.1f} MB) → {GTFS_DIR}/")
if os.path.exists(f"{DATA_DIR}/gtfs_emt.zip"):
    DOWNLOAD_LOG["GTFS"] = (GTFS_URL, datetime.fromtimestamp(os.path.getmtime(f"{DATA_DIR}/gtfs_emt.zip")).strftime("%Y-%m-%d"), "gtfs_emt.zip")

def make_synthetic_inputs():
    """Small fake EMT-like network so the pipeline can be tested end to end. NOT real data."""
    rng = np.random.default_rng(7)
    depots = DEPOTS.set_index("depot_name")[["latitude", "longitude"]]
    routes, shapes, trips, st, stops, freq = [], [], [], [], {}, []
    line_ids = ["1", "27", "34", "001", "N26", "145", "C1", "70", "U", "200", "150", "44"]
    CODE = {"1": "001", "27": "027", "34": "034", "001": "091", "N26": "526", "145": "145", "C1": "068", "70": "070", "U": "082", "200": "200", "150": "150", "44": "044"}
    for i, lid in enumerate(line_ids):
        d = depots.iloc[i % len(depots)]
        a = (d.latitude + rng.normal(0, .02), d.longitude + rng.normal(0, .02))
        b = (40.4168 + rng.normal(0, .02), -3.7038 + rng.normal(0, .02))
        n = 25; pts = [(a[0] + (b[0]-a[0])*k/(n-1) + rng.normal(0, .0008), a[1] + (b[1]-a[1])*k/(n-1) + rng.normal(0, .0008)) for k in range(n)]
        routes.append([CODE[lid], lid, 3])
        for dirn, seq in [(0, pts), (1, pts[::-1])]:
            sid = f"S{lid}_{dirn}"
            cum = 0
            for k, (la, lo) in enumerate(seq):
                if k: cum += haversine_km(seq[k-1][0], seq[k-1][1], la, lo)
                shapes.append([sid, la, lo, k+1, round(cum*1000, 1)])   # metres, like many feeds
            stop_ids = []
            for k in range(0, n, 4):
                s_id = f"{lid}_{dirn}_{k}"; stops[s_id] = seq[k]; stop_ids.append((s_id, k))
            start_h, end_h = (0.5, 5.5) if lid.startswith("N") else (6.0, 23.5)
            headway = 30 if lid.startswith("N") else int(rng.choice([6, 8, 10, 12, 15]))
            run_min = 40 + int(rng.integers(0, 25))
            t = start_h*60 + dirn*7
            j = 0
            while t < end_h*60:
                tid = f"T{lid}_{dirn}_{j}"; trips.append([CODE[lid], "WD", tid, sid, dirn]); freq.append([tid, f"{int(t//60):02d}:{int(t%60):02d}:00", f"{int(end_h):02d}:{int(end_h%1*60):02d}:00", headway*60])
                for m, (s_id, k) in enumerate(stop_ids):
                    tm = t + run_min * m / (len(stop_ids)-1)
                    hh, mm = divmod(int(round(tm)), 60); ts = f"{hh:02d}:{mm:02d}:00"
                    dist = [r[4] for r in shapes if r[0] == sid][k]
                    st.append([tid, ts, ts, s_id, m+1, dist])
                t += headway; j += 1
    os.makedirs(GTFS_DIR, exist_ok=True)
    class _W:   # writes each GTFS table as a loose .txt file, like the real upload
        def writestr(self, name, text): open(os.path.join(GTFS_DIR, name), "w", encoding="utf-8").write(text)
    z = _W()
    if True:
        z.writestr("agency.txt", "agency_id,agency_name,agency_url,agency_timezone\nEMT,EMT Madrid,https://www.emtmadrid.es,Europe/Madrid\n")
        z.writestr("routes.txt", pd.DataFrame(routes, columns=["route_id", "route_short_name", "route_type"]).assign(agency_id="EMT").to_csv(index=False))
        z.writestr("trips.txt", pd.DataFrame(trips, columns=["route_id", "service_id", "trip_id", "shape_id", "direction_id"]).to_csv(index=False))
        z.writestr("stop_times.txt", pd.DataFrame(st, columns=["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence", "shape_dist_traveled"]).to_csv(index=False))
        z.writestr("stops.txt", pd.DataFrame([[k, k, v[0], v[1]] for k, v in stops.items()], columns=["stop_id", "stop_name", "stop_lat", "stop_lon"]).to_csv(index=False))
        z.writestr("shapes.txt", pd.DataFrame(shapes, columns=["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence", "shape_dist_traveled"]).to_csv(index=False))
        z.writestr("calendar.txt", "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nWD,1,1,1,1,1,0,0,20261106,20271231\n")
        z.writestr("frequencies.txt", pd.DataFrame(freq, columns=["trip_id", "start_time", "end_time", "headway_secs"]).assign(exact_times=1).to_csv(index=False))  # EMT-style: every trip ALSO listed here
        z.writestr("calendar_dates.txt", "service_id,date,exception_type\nWD,20260319,2\n")
    # supply: long format, Spanish headers, ';' separator, latin-1 — like many datos.madrid.es files
    rows = []
    for d in pd.date_range("2026-01-01", "2026-08-31"):
        tdia = "FE" if d.weekday() == 6 else ("SA" if d.weekday() == 5 else "LA")
        for lid in line_ids:
            if lid == "44": continue   # one GTFS line missing from supply → tests the proxy path
            base = 3 if lid.startswith("N") else int(rng.integers(6, 22))
            for band in range(1, 10):
                f = 1.0 if band in (3, 7) else 0.7
                rows.append([CODE[lid], d.strftime("%Y-%m-%d"), tdia, band, max(1, int(base*f))])
    rows.append(["999", "2026-06-10", "LA", 3, 4])   # a supply code with no GTFS line
    pd.DataFrame(rows, columns=["Linea", "FechaSer", "TipoDiaMo", "CodFranja", "NumCCReal"]).to_csv(f"{DATA_DIR}/2026busoferta.csv", index=False)
    # fleet history
    fl = []
    for k in range(2400):
        alta = pd.Timestamp("2008-01-01") + pd.Timedelta(days=int(rng.integers(0, 6300)))
        tech = rng.choice(["GN", "EL", "H", "GB"], p=[0.74, 0.2, 0.005, 0.055])
        baja = (alta + pd.Timedelta(days=int(rng.integers(2500, 5000)))).strftime("%Y-%m-%d 00:00:00") if (tech == "GB" or rng.random() < 0.1) else "9999-12-31 00:00:00"
        row = [f"{k:04d}", alta.strftime("%Y-%m-%d 00:00:00"), baja, tech, "01"]
        fl.append(row); fl.append(row) if rng.random() < 0.5 else None     # duplicated rows, like the real file
    pd.DataFrame(fl, columns=["vehicleId", "dateIni", "dateEnd", "fuelType", "typeCapacity"]).to_csv(f"{DATA_DIR}/vehicles.csv", index=False)
    print("Synthetic inputs written (DEMO ONLY).")

def haversine_km(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2-lat1)/2)**2 + np.cos(lat1)*np.cos(lat2)*np.sin((lon2-lon1)/2)**2
    return 6371.0088 * 2 * np.arcsin(np.sqrt(a))

if SYNTHETIC_DEMO:
    make_synthetic_inputs()

# --- locate the files (no zip needed) ---
GTFS_REQUIRED = ["routes", "trips", "stop_times", "stops", "calendar"]
def find_gtfs_dir():
    """Looks in data/gtfs, data/, the current folder (Colab: /content) and any sub-folder up to 3 levels deep."""
    cands = [GTFS_DIR, DATA_DIR, ".", "/content", "/content/data"]
    for root, dirs, _ in os.walk("."):
        if root.count(os.sep) > 3 or "sample_data" in root or "/." in root: continue
        cands.append(root)
    for d in cands:
        if os.path.isdir(d) and all(os.path.exists(os.path.join(d, f + ".txt")) for f in ["routes", "trips", "stop_times", "stops"]):
            return os.path.normpath(d)
    raise FileNotFoundError(f"GTFS .txt files not found. Upload routes.txt, trips.txt, stop_times.txt, stops.txt, calendar(_dates).txt "
                            f"to the Colab file pane (any folder). Current folder: {os.getcwd()} → {sorted(os.listdir('.'))[:30]}")

def header_of(path):
    for enc in ("utf-8-sig", "latin-1"):
        try:
            with open(path, encoding=enc) as f: return f.readline().lower()
        except Exception: continue
    return ""

def find_csv(kind):
    """kind: 'supply' | 'fleet' | 'calendar'. Matches on file name first, then on the header row."""
    name_keys = {"supply": ["tramos", "disponib", "oferta", "300596"], "fleet": ["flota", "fleet", "vehicles", "vehiculos"], "calendar": ["calendar"]}[kind]
    head_keys = {"supply": ["franja", "tramo"], "fleet": ["alta", "matricul", "tecnolog", "combust"], "calendar": ["tipo", "dia"]}[kind]
    folders = list(dict.fromkeys([DATA_DIR, GTFS_PATH, ".", "/content"]))
    csvs = sorted({os.path.join(d, f) for d in folders if os.path.isdir(d) for f in os.listdir(d)
                   if os.path.isfile(os.path.join(d, f)) and f.lower().endswith(".csv")})
    csvs = [c for c in csvs if not c.startswith(OUT_DIR) and "outputs" not in c]
    by_name = [f for f in csvs if any(k in os.path.basename(f).lower() for k in name_keys)]
    if by_name: return by_name[-1]
    if kind == "calendar": return None
    by_head = [f for f in csvs if any(k in header_of(f) for k in head_keys)]
    return by_head[-1] if by_head else None

GTFS_PATH = find_gtfs_dir()
SUPPLY_FILE = SUPPLY_FILE or find_csv("supply")
FLEET_FILE = FLEET_FILE or find_csv("fleet")
if FLEET_FILE is None and os.path.exists(os.path.join(GTFS_PATH, "vehicles.csv")): FLEET_FILE = os.path.join(GTFS_PATH, "vehicles.csv")
CALENDAR_FILE = CALENDAR_FILE or find_csv("calendar")
print("GTFS folder:", GTFS_PATH, "→", sorted(f for f in os.listdir(GTFS_PATH) if f.endswith(".txt")))
for name, path in [("Supply", SUPPLY_FILE), ("Fleet", FLEET_FILE), ("Calendar", CALENDAR_FILE)]:
    print(f"{name:8s} {path or 'NOT FOUND'}" + (f"  ({os.path.getsize(path)/1e6:.1f} MB)" if path else ""))
assert SUPPLY_FILE and FLEET_FILE, "Supply or fleet CSV not found in data/: upload it or set SUPPLY_FILE / FLEET_FILE by hand"
print(pd.DataFrame(DOWNLOAD_LOG, index=["source", "downloaded", "version"]).T)

# ## 2. GTFS: active services on the reference date
# Services are selected with `calendar.txt` (weekday flag inside the start/end range) plus `calendar_dates.txt` (type 1 = added, type 2 = removed).


def read_any_csv(path_or_buf, **kw):
    """Robust reader for Spanish open-data CSVs (separator/encoding vary)."""
    for enc in ("utf-8-sig", "latin-1"):
        for sep in (None, ";", ","):
            try:
                if hasattr(path_or_buf, "seek"): path_or_buf.seek(0)
                df = pd.read_csv(path_or_buf, sep=sep, engine="python", encoding=enc, dtype=str, **kw)
                if df.shape[1] > 1: return df
            except Exception:
                continue
    raise ValueError(f"Could not parse {path_or_buf}")

GTFS_TABLES = ["agency", "routes", "trips", "stop_times", "stops", "shapes", "calendar", "calendar_dates", "feed_info", "frequencies"]
def load_gtfs(folder):
    """Reads loose GTFS .txt files from a folder (a .zip path also works)."""
    if str(folder).endswith(".zip"):
        tmp = os.path.join(DATA_DIR, "_gtfs_unzipped"); zipfile.ZipFile(folder).extractall(tmp); folder = tmp
    g = {}
    for key in GTFS_TABLES:
        path = os.path.join(folder, key + ".txt")
        if not os.path.exists(path): continue
        usecols = None
        if key == "stop_times":   # big file: read only the columns we use
            usecols = lambda c: c.strip().lower() in {"trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence", "shape_dist_traveled"}
        g[key] = pd.read_csv(path, dtype=str, usecols=usecols, encoding="utf-8-sig", skipinitialspace=True)
        g[key].columns = [c.strip().lower() for c in g[key].columns]
        for c in g[key].columns: g[key][c] = g[key][c].str.strip()
    missing = [t for t in ["routes", "trips", "stop_times", "stops"] if t not in g]
    assert not missing, f"Missing GTFS tables: {missing}"
    assert "calendar" in g or "calendar_dates" in g, "Need calendar.txt and/or calendar_dates.txt"
    return g

gtfs = load_gtfs(GTFS_PATH)
print({k: len(v) for k, v in gtfs.items()})
_bad = gtfs["stop_times"].stop_sequence.isna().sum() + gtfs["stop_times"].trip_id.isna().sum()
assert _bad == 0, f"stop_times.txt looks truncated ({_bad} incomplete rows): re-upload it or delete it and let Section 1 download the official GTFS"
if "feed_info" in gtfs: print(gtfs["feed_info"].T)

def active_service_ids(g, date):
    d = pd.Timestamp(date); ds = d.strftime("%Y%m%d"); wd = d.day_name().lower()
    act = set()
    if "calendar" in g:
        c = g["calendar"]
        act |= set(c.loc[(c.start_date <= ds) & (c.end_date >= ds) & (c[wd] == "1"), "service_id"])
    if "calendar_dates" in g:
        cd = g["calendar_dates"]; cd = cd[cd.date == ds]
        act |= set(cd.loc[cd.exception_type == "1", "service_id"]); act -= set(cd.loc[cd.exception_type == "2", "service_id"])
    return act

ref = pd.Timestamp(REFERENCE_DATE)
assert ref.weekday() in (1, 2), "Reference day must be a Tuesday or Wednesday (brief §2)"
services = active_service_ids(gtfs, REFERENCE_DATE)
cal_range = (gtfs["calendar"].start_date.min(), gtfs["calendar"].end_date.max()) if "calendar" in gtfs else (gtfs["calendar_dates"].date.min(), gtfs["calendar_dates"].date.max())
print(f"Active service_ids on {REFERENCE_DATE}: {len(services)} | calendar.txt range {cal_range}")
assert services, "No active services: the reference date is outside the feed validity"

if CALENDAR_FILE and os.path.exists(CALENDAR_FILE):   # EMT day-type calendar check (brief: validate weekday / non-holiday)
    cal = read_any_csv(CALENDAR_FILE); print("EMT calendar columns:", list(cal.columns)[:12])
    hit = cal[cal.apply(lambda r: r.astype(str).str.contains(ref.strftime("%d/%m/%Y")).any() or r.astype(str).str.contains(ref.strftime("%Y-%m-%d")).any(), axis=1)]
    print(hit.head())

# ## 3. Scheduled in-service kilometres per trip and per line
# Method, in priority order: (a) `stop_times.shape_dist_traveled` (last minus first stop), with the unit detected against the shape geometry; (b) the haversine length of the trip's shape; (c) the sum of stop-to-stop haversine distances (lower bound, flagged). Deadheading is **excluded** from `daily_km` and handled in Section 9.


routes = gtfs["routes"].copy()
routes["line_id"] = routes["route_short_name"].fillna(routes["route_id"]).str.strip()
if "route_type" in routes:   # keep buses only (3 = bus, 7xx = extended bus types)
    routes = routes[routes.route_type.astype(str).str.match(r"^(3|7\d\d)$")]
trips = gtfs["trips"].merge(routes[["route_id", "line_id"]], on="route_id")
trips = trips[trips.service_id.isin(services)].copy()
print(f"Active trips: {len(trips):,} on {trips.line_id.nunique()} lines")

st = gtfs["stop_times"]; st = st[st.trip_id.isin(set(trips.trip_id))].copy()
st["stop_sequence"] = st.stop_sequence.astype(int)
def to_min(s):
    p = s.str.split(":", expand=True).astype(float); return p[0]*60 + p[1] + p[2]/60
st["arr_min"] = to_min(st.arrival_time.fillna(st.departure_time)); st["dep_min"] = to_min(st.departure_time.fillna(st.arrival_time))
st = st.sort_values(["trip_id", "stop_sequence"])

# (b) shape geometric length
shape_len = pd.Series(dtype=float)
if "shapes" in gtfs:
    sh = gtfs["shapes"].copy()
    for c in ["shape_pt_lat", "shape_pt_lon"]: sh[c] = sh[c].astype(float)
    sh["shape_pt_sequence"] = sh.shape_pt_sequence.astype(int); sh = sh.sort_values(["shape_id", "shape_pt_sequence"])
    sh["seg"] = haversine_km(sh.shape_pt_lat.shift(), sh.shape_pt_lon.shift(), sh.shape_pt_lat, sh.shape_pt_lon)
    sh.loc[sh.shape_id != sh.shape_id.shift(), "seg"] = 0
    shape_len = sh.groupby("shape_id").seg.sum()

# (a) shape_dist_traveled in stop_times
first, last = st.groupby("trip_id").first(), st.groupby("trip_id").last()
tk = trips.set_index("trip_id")[["line_id", "shape_id"] if "shape_id" in trips else ["line_id"]].copy()
tk["start_min"], tk["end_min"] = first.dep_min, last.arr_min
tk["first_stop"], tk["last_stop"] = first.stop_id, last.stop_id
method = pd.Series("stops_haversine", index=tk.index)
if "shape_dist_traveled" in st and st.shape_dist_traveled.notna().mean() > 0.9:
    sdt = (last.shape_dist_traveled.astype(float) - first.shape_dist_traveled.astype(float))
    unit = 1.0
    if len(shape_len) and "shape_id" in tk:
        ratio = (sdt / tk.shape_id.map(shape_len)).replace([np.inf, -np.inf], np.nan).median()
        unit = 1000.0 if ratio > 100 else 1.0   # metres vs km
        print(f"shape_dist_traveled / geometric length median ratio = {ratio:.3f} → unit = {'m' if unit == 1000 else 'km'}")
    tk["km_sdt"] = sdt / unit
if len(shape_len) and "shape_id" in tk: tk["km_shape"] = tk.shape_id.map(shape_len)
stops = gtfs["stops"].set_index("stop_id")[["stop_lat", "stop_lon"]].astype(float)
st2 = st.join(stops, on="stop_id")
st2["seg"] = haversine_km(st2.stop_lat.shift(), st2.stop_lon.shift(), st2.stop_lat, st2.stop_lon)
st2.loc[st2.trip_id != st2.trip_id.shift(), "seg"] = 0
tk["km_stops"] = st2.groupby("trip_id").seg.sum()

tk["trip_km"] = tk["km_stops"]
if "km_shape" in tk: tk.loc[tk.km_shape.notna(), ["trip_km"]] = tk.km_shape; method[tk.get("km_shape", pd.Series(index=tk.index)).notna()] = "shape_geometry"
if "km_sdt" in tk:
    ok = tk.km_sdt.notna() & (tk.km_sdt > 0)
    if "km_shape" in tk:   # sanity: sdt within ±15% of geometry
        ok &= ((tk.km_sdt / tk.km_shape).between(0.85, 1.15) | tk.km_shape.isna())
    tk.loc[ok, "trip_km"] = tk.km_sdt; method[ok] = "shape_dist_traveled"
tk["method"] = method
print(tk.method.value_counts().to_string())

# --- frequencies.txt. In standard GTFS a trip listed there is a TEMPLATE repeated every headway_secs. But some feeds
# (EMT's included) list every real departure in trips.txt/stop_times.txt AND describe the headway in frequencies.txt.
# Expanding those would count each trip many times over. "auto" checks whether the frequency windows are already filled
# by explicit trips of the same shape; if they are, frequencies.txt is treated as descriptive and NOT expanded.
FREQ_MODE = "auto"   # "auto" | "expand" | "ignore"
if "frequencies" in gtfs and len(gtfs["frequencies"]) and FREQ_MODE != "ignore":
    fq = gtfs["frequencies"][gtfs["frequencies"].trip_id.isin(tk.index)].copy()
    fq["f_start"], fq["f_end"] = to_min(fq.start_time), to_min(fq.end_time)
    fq["hw_min"] = fq.headway_secs.astype(float) / 60
    fq["expected"] = ((fq.f_end - fq.f_start) / fq.hw_min).clip(lower=1)
    key_col = "shape_id" if "shape_id" in tk else "line_id"
    fq["k"] = fq.trip_id.map(tk[key_col])
    starts = {k: np.sort(g.values) for k, g in tk.groupby(key_col).start_min}
    fq["explicit"] = [np.searchsorted(starts.get(k, np.array([])), b, "left") - np.searchsorted(starts.get(k, np.array([])), a, "left")
                      for k, a, b in zip(fq.k, fq.f_start, fq.f_end)]
    fill = (fq.explicit / fq.expected).median()
    expand = FREQ_MODE == "expand" or fill < 0.5
    print(f"frequencies.txt: {len(fq):,} rows for {len(tk):,} active trips | explicit trips already cover {fill:.0%} of the frequency windows "
          f"→ {'EXPAND templates' if expand else 'NOT expanded (trips are already timetabled; frequencies.txt is descriptive)'}")
    if expand:
        rows = []
        for _, f in fq.iterrows():
            t0 = tk.loc[f.trip_id]; dur = t0.end_min - t0.start_min
            for k, dep in enumerate(np.arange(f.f_start, f.f_end, f.hw_min)):
                r = t0.copy(); r["start_min"], r["end_min"] = dep, dep + dur
                rows.append(r.rename(f"{f.trip_id}#{int(f.f_start)}_{k}"))
        n_before = len(tk)
        tk = pd.concat([tk.drop(index=list(set(fq.trip_id))), pd.DataFrame(rows)]); tk.index.name = "trip_id"
        print(f"   expanded: trips {n_before:,} → {len(tk):,}")
else:
    print("frequencies.txt: none / ignored — all trips are explicitly timetabled")
print(f"Trip km sanity: median {tk.trip_km.median():.2f} km, max {tk.trip_km.max():.1f} km")

stops_xy = stops
def line_stats(g):
    g = g.dropna(subset=["start_min", "end_min"])
    if g.empty:
        return pd.Series({"daily_km": 0.0, "n_trips": 0, "first_dep": np.nan, "last_arr": np.nan, "span_h": 0.0, "trip_hours": np.nan,
                          "gtfs_max_concurrent": 0, "term_a": None, "term_b": None})
    span = g.end_min.max() - g.start_min.min()
    hours = (g.end_min - g.start_min).sum() / 60
    # GTFS concurrency proxy: max trips simultaneously in progress (excludes layover → lower bound on vehicles)
    t = np.arange(int(g.start_min.min()), int(g.end_min.max()) + 1, 5)
    conc = ((g.start_min.values[:, None] <= t) & (g.end_min.values[:, None] > t)).sum(0).max() if len(t) else 0
    term = pd.concat([g.first_stop, g.last_stop]).value_counts().index[:2].tolist()
    return pd.Series({"daily_km": g.trip_km.sum(), "n_trips": len(g), "first_dep": g.start_min.min(), "last_arr": g.end_min.max(),
                      "span_h": span/60, "trip_hours": hours, "gtfs_max_concurrent": conc,
                      "term_a": term[0], "term_b": term[-1]})
_nan = int((tk.start_min.isna() | tk.end_min.isna()).sum())
print(f"Trips without a valid start/end time (excluded from line stats): {_nan}")
lines = tk.groupby("line_id").apply(line_stats).reset_index()
lines = lines[lines.n_trips > 0].reset_index(drop=True)
lines["speed_kmh"] = lines.daily_km / lines.trip_hours
lines["is_night"] = lines.line_id.str.upper().str.startswith("N")
for c in ["term_a", "term_b"]:
    lines[c + "_lat"] = lines[c].map(stops_xy.stop_lat); lines[c + "_lon"] = lines[c].map(stops_xy.stop_lon)
print(f"{len(lines)} active lines | total in-service km on {REFERENCE_DATE}: {lines.daily_km.sum():,.0f} km")
# plausibility: EMT ran ~101.9 M in-line km in 2025 (Carta de Servicios 2026) ≈ 279k km per average day; a working day is higher
_tot = lines.daily_km.sum()
print(f"Sanity vs EMT 2025 annual km/365 (~279k): ratio {_tot/279_000:.2f} → {'OK' if 0.8 <= _tot/279_000 <= 1.5 else '!! CHECK (trip duplication or units)'}")
print(lines.sort_values("daily_km", ascending=False).head(10)[["line_id", "daily_km", "n_trips", "span_h", "speed_kmh", "gtfs_max_concurrent"]].round(1).to_string(index=False))

# ## 4. peak_buses from EMT's published supply data (mandatory source)
# `peak_buses` = the maximum, across the reference date's time bands, of buses allocated to the line. Columns are auto-detected. If detection fails, set `SUPPLY_COLS` by hand. If the exact date isn't in the file, the closest same-weekday date is used and documented.


SUPPLY_COLS = {"date": "FechaSer", "line": "Linea", "band": "CodFranja", "buses": "NumCCReal", "daytype": "TipoDiaMo"}   # EMT 2026 file
SUPPLY_DATE = None   # e.g. "2026-06-10" to force a supply day; None = automatic
sup = read_any_csv(SUPPLY_FILE)
print("Supply columns:", list(sup.columns)); print(sup.head(3).to_string())

def norm(s): return re.sub(r"[^a-z0-9]", "", str(s).lower().replace("í", "i").replace("é", "e").replace("á", "a").replace("ó", "o").replace("ú", "u"))
def pick(cols, *keys):
    for k in keys:
        for c in cols:
            if k in norm(c): return c
cols = list(sup.columns)
if all(v in cols for k, v in SUPPLY_COLS.items() if k != "daytype"):
    C = dict(SUPPLY_COLS)
else:   # other file layouts: auto-detect
    C = {"date": pick(cols, "fecha", "date"), "line": pick(cols, "linea", "line"), "band": pick(cols, "franja", "tramo", "band"),
         "buses": pick(cols, "numcc", "autobus", "dotacion", "oferta", "buses", "vehiculo", "coches"), "daytype": pick(cols, "tipodia", "daytype")}
print("Columns used:", C)
raw = sup[C["date"]].astype(str).str.strip(); iso = raw.str.match(r"^\d{4}-\d{2}-\d{2}")
sup["date"] = pd.to_datetime(pd.Series(np.where(iso, raw.str[:10], None), index=sup.index), format="%Y-%m-%d", errors="coerce")
sup.loc[~iso, "date"] = pd.to_datetime(raw[~iso], dayfirst=True, errors="coerce")
sup["date"] = pd.to_datetime(sup["date"])
sup["line_raw"] = sup[C["line"]].astype(str).str.strip()
sup["buses"] = pd.to_numeric(sup[C["buses"]].astype(str).str.replace(",", "."), errors="coerce")
sup["band"] = sup[C["band"]].astype(str).str.strip()
sup["daytype"] = sup[C["daytype"]].astype(str).str.strip().str.upper() if C.get("daytype") in sup else "LA"
print(f"Supply covers {sup.date.min().date()} → {sup.date.max().date()} | day types: {sup.daytype.value_counts().to_dict()}")

# supply day: same weekday as the reference date, ordinary working day (day type of Tue/Wed), during the school term:
# excludes Christmas (22 Dec–7 Jan), Easter week 2026 (28 Mar–6 Apr) and summer timetable / school holidays (15 Jun–15 Sep)
days = sup.groupby(sup.date.dt.normalize()).daytype.agg(lambda x: x.mode().iat[0])
workday_code = days[days.index.weekday.isin([1, 2])].mode().iat[0]
def normal_day(d):
    md = (d.month, d.day)
    return not ((6, 15) <= md <= (9, 15) or md >= (12, 22) or md <= (1, 7) or pd.Timestamp("2026-03-28") <= d <= pd.Timestamp("2026-04-06"))
cands = [d for d, t in days.items() if t == workday_code and d.weekday() == ref.weekday() and normal_day(d)]
if SUPPLY_DATE:   supply_date = pd.Timestamp(SUPPLY_DATE)
elif ref in days.index: supply_date = ref
else:
    supply_date = min(cands, key=lambda d: abs(d - ref))
    print(f"!! {REFERENCE_DATE} not in supply file → closest ordinary school-term {ref.day_name()}: {supply_date.date()} (day type '{workday_code}') — document in report")
s_day = sup[sup.date.dt.normalize() == supply_date]
peak_by_line = s_day.groupby(["line_raw", "band"]).buses.sum().groupby("line_raw").max()   # sum within band, max across bands
print(f"Supply date {supply_date.date()} ({supply_date.day_name()}): {len(peak_by_line)} lines, sum of peaks = {peak_by_line.sum():,.0f} buses")

# --- map supply line ids to GTFS line ids.
# EMT's supply file uses 3-digit internal codes ("001" = line 1, night/letter lines have their own numbers).
# GTFS may carry that code in route_id. Two schemes are tested and the one matching more lines wins:
#   A: supply code ↔ digits of GTFS route_id      B: supply code ↔ GTFS public name (route_short_name)
# Note the Cero lines are public names "001"/"002" in GTFS, which are NOT supply "001"/"002" (= lines 1 and 2) under scheme B.
LINE_ID_MAP = {}   # manual fixes after reading the printout: {"supply_code": "gtfs_line_id"}
def as_int(x):
    x = str(x).strip(); return str(int(x)) if x.isdigit() else x.upper()
rt = routes[["route_id", "line_id"]].drop_duplicates()
rt = rt[rt.line_id.isin(set(lines.line_id))]
keyA = {}
for rid, lid in zip(rt.route_id, rt.line_id):
    d = re.sub(r"\D", "", str(rid))
    if d: keyA.setdefault(str(int(d)), set()).add(lid)
keyA = {k: next(iter(v)) for k, v in keyA.items() if len(v) == 1}
keyB = {}
for lid in set(lines.line_id):
    if lid.isdigit() and lid != str(int(lid)): continue      # "001", "002" (Cero lines) are not keyed as 1, 2
    keyB[as_int(lid)] = lid
def try_scheme(K): return {s: K[as_int(s)] for s in peak_by_line.index if as_int(s) in K}
mA, mB = try_scheme(keyA), try_scheme(keyB)
print("GTFS route_id examples:", rt.head(8).values.tolist())
print(f"Scheme A (route_id) matches {len(mA)} supply codes | Scheme B (public name) matches {len(mB)}")
primary, secondary = (mA, mB) if len(mA) > len(mB) else (mB, mA)
mapping = dict(primary)
used = set(mapping.values())
for s_, g_ in secondary.items():
    if s_ not in mapping and g_ not in used: mapping[s_] = g_; used.add(g_)
mapping.update(LINE_ID_MAP)
peak = peak_by_line.rename(index=mapping)
peak = peak[peak.index.isin(set(lines.line_id))].groupby(level=0).max()
lines["peak_supply"] = lines.line_id.map(peak)
unmatched_supply = sorted(set(peak_by_line.index) - set(mapping))
missing = lines.loc[lines.peak_supply.isna(), "line_id"].tolist()
print(f"Matched {lines.peak_supply.notna().sum()}/{len(lines)} GTFS lines")
print("Supply codes not matched (code: peak buses):", {s_: int(peak_by_line[s_]) for s_ in unmatched_supply})
print("GTFS lines without supply record:", missing)
print("Check a few matches →", {s_: mapping[s_] for s_ in list(mapping)[:12]})

# proxy for GTFS lines without supply record: GTFS concurrency × calibrated ratio (median supply/concurrency on matched lines) — P
m = lines.peak_supply.notna() & (lines.gtfs_max_concurrent > 0)
ratio = (lines.loc[m, "peak_supply"] / lines.loc[m, "gtfs_max_concurrent"]).median()
lines["peak_buses"] = lines.peak_supply
lines.loc[lines.peak_buses.isna(), "peak_buses"] = np.ceil(lines.gtfs_max_concurrent * ratio)
if not 0.6 <= ratio <= 2.0: print(f"!! calibration ratio {ratio:.2f} is implausible (expected ~0.8–1.5): check trips/frequencies and line matching")
lines["peak_buses"] = lines.peak_buses.clip(lower=1).astype(int)
lines["peak_source"] = np.where(lines.peak_supply.notna(), "EMT supply (V)", f"proxy: GTFS concurrency x {ratio:.2f} (P)")
print(f"Calibration ratio supply/GTFS-concurrency = {ratio:.2f} (layover + recovery). Lines on proxy → list in report: {missing}")

# ## 5. Per-line energy and charging strategy (File 2 core)
# * `km_per_bus_day = daily_km / peak_buses` (average, not a duty block)
# * `charging_strategy`: **Depot** if and only if km/bus ≤ effective range (Rule 2). Above range: **Opportunity** if the extra energy can be recovered at termini (`OPP_*` assumptions), otherwise **Not_feasible**.
# * Sensitivity (mandatory): a **long-block proxy** = a bus that runs the line's whole first-to-last span at its commercial speed, plus depot deadhead.


lines["bus_type"] = np.where(lines.line_id.isin(ARTICULATED_LINES), "Articulated", "Standard")
lines["km_per_bus_day"] = lines.daily_km / lines.peak_buses
lines["energy_kwh_bus_day"] = lines.km_per_bus_day * lines.bus_type.map(KWH_KM)
lines["range_km"] = lines.bus_type.map(RANGE_KM)
lines["trips_per_bus"] = lines.n_trips / lines.peak_buses
lines["extra_kwh"] = ((lines.km_per_bus_day - lines.range_km).clip(lower=0) * lines.bus_type.map(KWH_KM))
lines["opp_kwh_available"] = lines.trips_per_bus * OPP_DWELL_MIN/60 * OPP_KW * CHG_EFF * OPP_UTIL
lines["charging_strategy"] = np.select(
    [lines.km_per_bus_day <= lines.range_km, lines.extra_kwh <= lines.opp_kwh_available],
    ["Depot", "Opportunity"], "Not_feasible")
print(lines.charging_strategy.value_counts().to_string())
print(lines.sort_values("km_per_bus_day", ascending=False).head(12)[["line_id", "bus_type", "daily_km", "peak_buses", "km_per_bus_day", "energy_kwh_bus_day", "charging_strategy"]].round(1).to_string(index=False))

# ## 6. Line → depot allocation (transparent rule + validation)
# **Base rule (A):** 1) evidence overrides (e.g., line 34 → Carabanchel); 2) every other line goes to the depot nearest **either terminus** (straight-line km). This is a proxy for the morning pull-out deadhead; 3) lines already battery-electric at end-2025 are kept at depots with enough charging points today (points × 1.44 buses/point, EMT's 2025 ratio), and line 145 (hydrogen) at Entrevías, where the hydrogen station is; 4) a capacity check moves the lines with the smallest distance penalty out of any depot whose implied fleet (`active/(1−r)`) exceeds its capacity. Night lines follow the same rule. One primary depot per line (planning approximation, not EMT's roster).
# 
# ### 6b. Real vehicle duties from GTFS `block_id`: does one night charge last the whole day?
# EMT's GTFS gives every trip a `block_id` (e.g. `LA027_005` = the 5th bus of line 27 on working days). A block is the chain of trips **one vehicle** runs from pull-out to pull-in, so this gives the real km of every scheduled bus, not the line average used in File 2 (Rule 2 keeps the average; this section is the per-bus check the brief asks for).
# * `block_km` = in-service km of the block's trips + pull-out/pull-in deadhead (2 × straight-line distance to its depot × `ROAD_FACTOR`) — D/A
# * Above effective range (300 km Standard / 240 km Articulated), the shortfall is covered by the cheapest fix that fits the block's own timetable:
#   1. **Midday depot top-up**: the block's longest break (≥ `MIDDAY_MIN_GAP_MIN`) minus the round trip to the depot, at 100 kW × 0.90
#   2. **Terminal opportunity charging**: the block's terminal recovery time at `OPP_KW` × 0.90 × `OPP_UTIL`. EMT's GTFS chains trips back-to-back (next departure = previous arrival + <1 min), i.e. recovery is **embedded in the running times**, so recovery = max(explicit layovers of 5–59 min, `EMBEDDED_RECOVERY_MIN` per trip) — A
#   3. Otherwise **bus swap**: one extra vehicle takes over part of the duty (extra fleet)


GEOCODE = not SYNTHETIC_DEMO   # OpenStreetMap Nominatim (needs internet). A result is accepted only if it lies within 3 km of the prior point.
DEPOTS["coord_source"] = "approximate (P)"
if GEOCODE:
    try:
        import time
        from geopy.geocoders import Nominatim
        geo = Nominatim(user_agent="ie-datathon-emt-objective1", timeout=10)
        for i, r in DEPOTS.iterrows():
            for q in [f"Centro de Operaciones EMT {r.depot_name}, Madrid", f"Cocheras EMT {r.depot_name}, Madrid", r.address]:
                loc = geo.geocode(q); time.sleep(1.1)   # usage policy: max 1 request/s
                if loc and haversine_km(r.latitude, r.longitude, loc.latitude, loc.longitude) < 3:
                    DEPOTS.loc[i, ["latitude", "longitude", "coord_source"]] = [loc.latitude, loc.longitude, f"OSM Nominatim: '{q}'"]; break
    except Exception as e:
        print("Geocoding unavailable, approximate coordinates kept:", repr(e)[:120])
print(DEPOTS[["depot_name", "latitude", "longitude", "coord_source"]].to_string(index=False))
depots_model = DEPOTS.copy()
if LA_ELIPA_MODE == "closed":
    depots_model = depots_model[depots_model.depot_name != "La Elipa"]

def allocate(lines, depots, overrides, prior=None, reserve=0.1):
    D = depots.set_index("depot_name")
    dist = pd.DataFrame({d: np.minimum(haversine_km(lines.term_a_lat.values, lines.term_a_lon.values, r.latitude, r.longitude),
                                       haversine_km(lines.term_b_lat.values, lines.term_b_lon.values, r.latitude, r.longitude))
                         for d, r in D.iterrows()}, index=lines.line_id)
    assign = dist.idxmin(axis=1)
    if prior:
        for d, ls in prior.items():
            for l in ls:
                if l in assign.index and d in D.index: assign[l] = d
    fixed = set()
    for l, d in overrides.items():
        if l in assign.index and d in D.index: assign[l] = d; fixed.add(l)
    pk = lines.set_index("line_id").peak_buses
    # 2025 consistency: battery-electric lines go to depots with enough charging points today (smallest distance penalty first)
    bev = [l for l in assign.index if l in ZE_LINES_2025 and l not in H2_LINES and l not in fixed]
    zcap = pd.Series(BEV_CAP_2025).reindex(D.index).fillna(0)
    for _ in range(500):
        zl = pk[bev].groupby(assign[bev]).sum().reindex(D.index, fill_value=0)
        over = zl[zl > zcap]
        if over.empty: break
        d = over.index[0]; best = None
        for l in [l for l in bev if assign[l] == d]:
            for d2 in D.index:
                if d2 == d or zl[d2] + pk[l] > zcap[d2]: continue
                pen = dist.loc[l, d2] - dist.loc[l, d]
                if best is None or pen < best[0]: best = (pen, l, d2)
        if best is None: print("!! BEV lines cannot all fit the 2025 charging points of", d); break
        assign[best[1]] = best[2]
    fixed |= set(bev)
    cap_active = D.capacity_buses * (1 - reserve)
    for _ in range(500):   # greedy capacity repair
        load = pk.groupby(assign).sum().reindex(D.index, fill_value=0)
        over = load[load > cap_active]
        if over.empty: break
        d = over.index[0]
        cand = [l for l in assign.index[assign == d] if l not in fixed]
        best = None
        for l in cand:
            for d2 in D.index:
                if d2 == d or load[d2] + pk[l] > cap_active[d2]: continue
                pen = dist.loc[l, d2] - dist.loc[l, d]
                if best is None or pen < best[0]: best = (pen, l, d2)
        if best is None: print("!! capacity cannot be satisfied for", d); break
        assign[best[1]] = best[2]
    return assign, dist

r_prelim = RESERVE_RATIO if RESERVE_RATIO is not None else 0.12
assign, dist = allocate(lines, depots_model, DEPOT_OVERRIDES, DEPOT_PRIOR if USE_DEPOT_PRIOR else None, reserve=r_prelim)
lines["depot_name"] = lines.line_id.map(assign)
lines["dist_to_depot_km"] = [dist.loc[l, d] for l, d in zip(lines.line_id, lines.depot_name)]
alloc = lines.groupby("depot_name").agg(n_lines=("line_id", "count"), active_buses=("peak_buses", "sum"), mean_dist_km=("dist_to_depot_km", "mean")).round(1)
print(alloc.join(DEPOTS.set_index("depot_name").capacity_buses).to_string())
_bev = lines[lines.line_id.isin(ZE_LINES_2025 - H2_LINES)]
chk25 = pd.DataFrame({"BEV_peak_buses_2025": _bev.groupby("depot_name").peak_buses.sum(), "points_2025": pd.Series(POINTS_2025),
                      "BEV_capacity_2025": pd.Series(BEV_CAP_2025)}).fillna(0).astype(int)
chk25["fits"] = chk25.BEV_peak_buses_2025 <= chk25.BEV_capacity_2025
print(f"\n2025 consistency (lines already electric sit where they can charge today; {BEV_PER_POINT_2025} buses/point; H2 line 145 at Entrevías):")
print(chk25.to_string())

# validation against the public prior (P): share of prior lines that the rule puts at the same depot
for d, ls in DEPOT_PRIOR.items():
    ls = [l for l in ls if l in set(lines.line_id)]
    if ls: print(f"Prior check {d}: {np.mean([assign.get(l) == d for l in ls]):.0%} of {len(ls)} prior lines allocated to {d}")

ROAD_FACTOR = 1.3                 # A: road / straight-line distance
DEADHEAD_KMH = 20                 # A: average urban speed of a deadhead run
MIDDAY_MIN_GAP_MIN = 60           # A: shortest break worth a depot return
EMBEDDED_RECOVERY_MIN = 3         # A: usable terminal dwell per trip when the timetable embeds recovery in running time
blocks = pd.DataFrame()
if "block_id" in trips and trips.block_id.notna().mean() > 0.9:
    bt = tk.join(trips.set_index("trip_id")[["block_id"]]).dropna(subset=["start_min", "end_min", "block_id"]).sort_values(["block_id", "start_min"])
    bt["gap"] = bt.start_min - bt.groupby("block_id").end_min.shift()
    lay = bt.gap.where(bt.gap.between(OPP_DWELL_MIN, 59.99))
    blocks = bt.assign(lay=lay).groupby("block_id").agg(
        line_id=("line_id", lambda x: x.mode().iat[0]), n_lines=("line_id", "nunique"), n_trips=("trip_km", "size"),
        service_km=("trip_km", "sum"), start_min=("start_min", "min"), end_min=("end_min", "max"),
        max_gap_min=("gap", "max"), layover_min=("lay", "sum"))
    blocks = blocks.join(lines.set_index("line_id")[["depot_name", "dist_to_depot_km", "bus_type"]], on="line_id")
    blocks["deadhead_km"] = 2 * blocks.dist_to_depot_km * ROAD_FACTOR
    blocks["block_km"] = blocks.service_km + blocks.deadhead_km
    blocks["range_km"] = blocks.bus_type.map(RANGE_KM)
    blocks["energy_kwh"] = blocks.block_km * blocks.bus_type.map(KWH_KM)
    blocks["shortfall_kwh"] = ((blocks.block_km - blocks.range_km).clip(lower=0)) * blocks.bus_type.map(KWH_KM)
    rt_h = blocks.deadhead_km / DEADHEAD_KMH                                     # depot round trip during the break
    blocks["midday_kwh"] = np.where(blocks.max_gap_min >= MIDDAY_MIN_GAP_MIN,
                                    (blocks.max_gap_min.fillna(0) / 60 - rt_h).clip(lower=0) * CHARGER_KW * CHG_EFF, 0)
    print(f"Median gap between consecutive trips of a block: {bt.gap.median():.1f} min → recovery is "
          f"{'embedded in running times' if bt.gap.median() < 2 else 'explicit in the timetable'}")
    blocks["recovery_min"] = np.maximum(blocks.layover_min.fillna(0), blocks.n_trips * EMBEDDED_RECOVERY_MIN)
    blocks["opp_kwh"] = blocks.recovery_min / 60 * OPP_KW * CHG_EFF * OPP_UTIL
    blocks["fix"] = np.select([blocks.shortfall_kwh <= 0, blocks.shortfall_kwh <= blocks.midday_kwh, blocks.shortfall_kwh <= blocks.opp_kwh],
                              ["Depot only", "Midday depot top-up", "Terminal opportunity"], "Bus swap")
    blocks["over_range"] = blocks.shortfall_kwh > 0

    # --- validation against the line model
    print(f"Blocks (scheduled vehicles) on {REFERENCE_DATE}: {len(blocks):,} | interlined blocks (>1 line): {(blocks.n_lines > 1).sum()}")
    print(f"Σ block service km = {blocks.service_km.sum():,.0f} vs Σ line daily_km = {lines.daily_km.sum():,.0f} (must match)")
    bpl = blocks.groupby("line_id").size()
    cmp_ = lines.set_index("line_id").peak_buses.to_frame().join(bpl.rename("n_blocks"))
    print(f"Σ blocks {int(cmp_.n_blocks.sum())} vs Σ peak_buses (EMT supply) {int(cmp_.peak_buses.sum())} | "
          f"line-level correlation {cmp_.corr().iloc[0, 1]:.2f} (blocks include short peak-only duties, so ≥ peak)")
    print("\nBlock km distribution (km):"); print(blocks.block_km.describe(percentiles=[.5, .75, .9, .95, .99]).round(1).to_string())
    print(f"\nBuses whose real duty exceeds range: {blocks.over_range.sum()} of {len(blocks)} ({blocks.over_range.mean():.1%}) "
          f"vs {int((lines.charging_strategy != 'Depot').sum())} lines above range on the line average")
    print(blocks.fix.value_counts().to_string())
    _o = blocks[blocks.over_range]
    print(f"Upper estimate: {int((_o.service_km <= _o.range_km).sum())} of these {len(_o)} exceed range only because of the estimated depot deadhead")
    _cal = _o[_o.line_id.isin(ZE_LINES_2025)].groupby("line_id").size()
    print(f"Reality check: EMT already runs these zero-emission lines all day, yet the model flags buses on them: {_cal.to_dict()} "
          f"→ the brief's 300/240 km effective range is conservative; read the bus count as 'up to'")

    # --- per line
    g = blocks.groupby("line_id")
    lb = pd.DataFrame({"n_blocks": g.size(), "blocks_over_range": g.over_range.sum(), "max_block_km": g.block_km.max(),
                       "p90_block_km": g.block_km.quantile(.9), "midday_topups": g.fix.apply(lambda f: (f == "Midday depot top-up").sum()),
                       "opp_blocks": g.fix.apply(lambda f: (f == "Terminal opportunity").sum()), "extra_buses_swap": g.fix.apply(lambda f: (f == "Bus swap").sum())})
    lb["share_blocks_over_range"] = lb.blocks_over_range / lb.n_blocks
    lines = lines.drop(columns=[c for c in lb.columns if c in lines], errors="ignore").merge(lb, left_on="line_id", right_index=True, how="left")
    lines["block_fix"] = np.select([lines.extra_buses_swap > 0, lines.opp_blocks > 0, lines.midday_topups > 0, lines.blocks_over_range > 0],
                                   ["Bus swap needed", "Terminal opportunity", "Midday depot top-up", "Mixed"], "Depot only")
    print("\nLines by operational fix (worst block):"); print(lines.block_fix.value_counts().to_string())
    print(lines.loc[lines.blocks_over_range > 0].sort_values("max_block_km", ascending=False)
          [["line_id", "bus_type", "depot_name", "km_per_bus_day", "n_blocks", "blocks_over_range", "max_block_km", "charging_strategy", "block_fix"]]
          .head(25).round(0).to_string(index=False))

    # --- per depot: daytime charging need and extra fleet
    dep_blk = blocks.groupby("depot_name").agg(blocks=("fix", "size"), over_range=("over_range", "sum"),
                                               midday_topups=("fix", lambda f: (f == "Midday depot top-up").sum()),
                                               opp_blocks=("fix", lambda f: (f == "Terminal opportunity").sum()),
                                               extra_buses_swap=("fix", lambda f: (f == "Bus swap").sum()),
                                               midday_mwh=("shortfall_kwh", lambda x: x[blocks.loc[x.index, "fix"] == "Midday depot top-up"].sum() / 1000))
    dep_blk["midday_mw_if_simultaneous"] = dep_blk.midday_topups * CHARGER_KW / 1000
    print("\nPer depot (supplementary to File 3):"); print(dep_blk.round(2).to_string())
    blocks.to_csv(f"{OUT_DIR}/blocks_per_bus.csv")
else:
    print("No block_id in trips.txt → per-bus check falls back to the long-block proxy in Section 9")
    for c in ["n_blocks", "blocks_over_range", "max_block_km", "p90_block_km", "share_blocks_over_range"]: lines[c] = np.nan
    lines["block_fix"] = "n/a"

# ## 7. Line–depot–fleet reconciliation (31-Dec-2025 baseline)
# The baseline is rebuilt from the fleet-history dataset (buses whose entry date is on or before 31-Dec-2025 and with no retirement date before it) and compared with EMT's published figures. Reserve buses = baseline fleet − Σ peak_buses, spread over depots in proportion to active allocation. **They are not added to `buses_assigned`** (brief §4.2 step 5).


FLEET_COLS = {"id": "vehicleId", "in": "dateIni", "out": "dateEnd", "tech": "fuelType", "length": "typeCapacity"}   # EMT fleet file
FUEL_MAP = {"EL": "BEV", "H": "H2", "GN": "CNG", "GB": "Other", "DE": "Other", "ET": "Other"}   # EL electric, H hydrogen, GN CNG; DE/GB/ET legacy fuels
fl = read_any_csv(FLEET_FILE); fc = list(fl.columns)
print("Fleet columns:", fc)
if all(v in fc for v in FLEET_COLS.values()):
    F = dict(FLEET_COLS)
else:
    F = {"id": pick(fc, "vehicle", "matric", "id"), "in": pick(fc, "dateini", "alta", "inicio"), "out": pick(fc, "dateend", "baja", "fin"),
         "tech": pick(fc, "fuel", "tecnolog", "combust"), "length": pick(fc, "longitud", "typecap", "tipo")}
print("Columns used:", F)

def parse_dates(col):
    raw = fl[col].astype(str).str.strip(); iso = raw.str.match(r"^\d{4}-\d{2}-\d{2}")
    out = pd.to_datetime(pd.Series(np.where(iso, raw.str[:10], None), index=fl.index), format="%Y-%m-%d", errors="coerce")
    out[~iso] = pd.to_datetime(raw[~iso], dayfirst=True, errors="coerce")
    return pd.to_datetime(out)
fl["d_in"], fl["d_out"] = parse_dates(F["in"]), parse_dates(F["out"])
raw_end = fl[F["out"]].astype(str).str.strip()
fl["end_open"] = raw_end.str.startswith("9999") | raw_end.isin(["", "nan", "None", "NaT"])   # 9999-12-31 = still in service

def tech_class(t):
    t0 = str(t).strip().upper()
    if t0 in FUEL_MAP: return FUEL_MAP[t0]
    t = norm(t0)
    if "hidr" in t or "hydrog" in t or "h2" in t: return "H2"
    if "elec" in t and "hibr" not in t and "hybr" not in t: return "BEV"
    if "gnc" in t or "gas" in t or "cng" in t: return "CNG"
    return "Other"
fl["tech"] = fl[F["tech"]].map(tech_class)
print("\nfuelType → class:"); print(fl.groupby([F["tech"], "tech"]).size().rename("rows").to_string())
print(f"Rows {len(fl):,} | unique vehicles {fl[F['id']].nunique():,} | still in service (9999) {fl.end_open.sum():,} — duplicates are de-duplicated by vehicle id")

def stock(date):
    d = pd.Timestamp(date)
    a = fl[(fl.d_in <= d) & (fl.end_open | (fl.d_out > d))].drop_duplicates(F["id"], keep="last")
    return a.tech.value_counts()
base = stock("2025-12-31"); base2020 = stock("2020-12-31")
recon = pd.DataFrame({"fleet_history_2025": base, "published_accounts_2025": pd.Series(PUBLISHED_BASELINE)}).fillna(0).astype(int)
recon.loc["TOTAL"] = recon.sum(); print(recon.to_string())
print("Other published totals at 31-Dec-2025: Carta de Servicios 2026 = 2,210 | CRTM = 2,215 | latest entry date in file:", fl.d_in.max().date())
BASELINE_SOURCE = "fleet_history"   # matches Carta de Servicios 2,210; reproducible from data
BL = base if BASELINE_SOURCE == "fleet_history" else pd.Series(PUBLISHED_BASELINE)
BL = BL.reindex(["BEV", "H2", "CNG", "Other"]).fillna(0).astype(int)
FLEET_2025 = int(BL.sum()); ZE_2025 = int(BL["BEV"] + BL["H2"])
print(f"Baseline used ({BASELINE_SOURCE}): {FLEET_2025} buses = {BL.to_dict()} | ZE {ZE_2025} ({ZE_2025/FLEET_2025:.1%})")

# Articulated stock vs the articulated lines' peak (bus type evidence check)
if F.get("length") in fl:
    _act = fl[(fl.d_in <= pd.Timestamp("2025-12-31")) & (fl.end_open | (fl.d_out > pd.Timestamp("2025-12-31")))].drop_duplicates(F["id"], keep="last")
    print("Active fleet by typeCapacity × technology (31-Dec-2025):"); print(pd.crosstab(_act[F["length"]].astype(str).str.strip(), _act.tech).to_string())
    n_art = int((_act[F["length"]].astype(str).str.strip().str.zfill(2) == ARTICULATED_CODE).sum())
    pk_art = int(lines.loc[lines.line_id.isin(ARTICULATED_LINES), "peak_buses"].sum())
    print(f"Articulated buses in fleet (code {ARTICULATED_CODE}): {n_art} | peak of articulated lines {sorted(ARTICULATED_LINES)}: {pk_art} "
          f"→ {'covered' if n_art >= pk_art else '!! fleet smaller than peak'}; the other {max(n_art - pk_art, 0)} rotate on unevidenced lines (treated as Standard)")

# S0 input for the scenario teammate: unadjusted 2021–2025 pace (brief Objective 3)
ze20, ze25 = int(base2020.get("BEV", 0) + base2020.get("H2", 0)), int(base.get("BEV", 0) + base.get("H2", 0))
print(f"S0 unadjusted pace = ({ze25} − {ze20}) / 5 = {(ze25 - ze20)/5:.1f} ZE buses / year (fleet-history basis)")

active_total = int(lines.peak_buses.sum())
reserve_ratio = RESERVE_RATIO if RESERVE_RATIO is not None else 1 - active_total / FLEET_2025
reserve_total = FLEET_2025 - active_total
rec = lines.groupby("depot_name").peak_buses.sum().rename("active_peak").to_frame()
rec["reserve_alloc"] = np.round(rec.active_peak / active_total * reserve_total).astype(int)
rec.iloc[rec.active_peak.values.argmax(), rec.columns.get_loc("reserve_alloc")] += reserve_total - rec.reserve_alloc.sum()   # rounding fix keeps the total exact
rec["fleet_based_est"] = rec.active_peak + rec.reserve_alloc
rec = rec.join(DEPOTS.set_index("depot_name")[["capacity_buses"]]); rec["utilisation"] = (rec.fleet_based_est / rec.capacity_buses).round(2)
rec.loc["TOTAL"] = rec.sum(numeric_only=True); rec.loc["TOTAL", "utilisation"] = np.nan
print(f"Σ peak_buses = {active_total} | baseline fleet = {FLEET_2025} | unallocated reserve = {reserve_total} ({reserve_ratio:.1%})")
print(rec.to_string())
if not 0.03 <= reserve_ratio <= 0.30: print(f"!! Reserve ratio {reserve_ratio:.1%} is implausible: check the line-id matching and the supply date before going on")
if abs(reserve_ratio - r_prelim) > 0.03: print(f"Note: capacity check used r={r_prelim:.2f}; data-derived r={reserve_ratio:.2f}. Set RESERVE_RATIO and re-run if it matters.")

# ## 8. Depot energy, power, connection hypotheses and readiness (File 3)
# * `night_energy_mwh = Σ peak_buses × energy_kwh_bus_day / 1000`, all lines, whatever their strategy (conservative)
# * `peak_mw_unmanaged = buses_assigned × 100 kW / 1000`; `peak_mw_managed = night_energy / (7 h × 0.90)`
# * `connection_mw_estimate`: **Evidenced** where a public figure exists (Sanchinarro 8 MW, La Elipa 40 MW substation), otherwise **Estimated** from planned points × EMT's documented Carabanchel density (10 MVA / 118 pantographs). Sensitivities: points × 100 kW × 0.6 (planned and 2025 points).
# * Readiness (Rule 4): Ready ≤ 1.0×, Upgrade ≤ 1.5×, Critical > 1.5× the connection. Indicative only.


def connection_mw(points, kw=KW_PER_POINT, div=DIVERSITY): return {d: round(p * kw * div / 1000, 2) for d, p in points.items()}
CONN = {"existing_2025": connection_mw(POINTS_2025), "planned": connection_mw(POINTS_PLANNED),
        "evidence": {d: v[0] for d, v in CONNECTION_EVIDENCE.items()}}
CONN_EVID = {"evidence": {d: v[1] for d, v in CONNECTION_EVIDENCE.items()}}   # other cases are all Estimated
print(pd.DataFrame(CONNECTION_EVIDENCE, index=["MW", "connection_evidence", "source / method"]).T.to_string())
if GRID_NODE_MW: CONN["grid_node"] = GRID_NODE_MW

def readiness(managed, conn):
    if conn is None or conn <= 0: return "Critical"
    return "Ready" if managed <= conn else ("Upgrade" if managed <= 1.5 * conn else "Critical")

def build_file3(lines, conn_case):
    g = lines.assign(e=lines.peak_buses * lines.energy_kwh_bus_day).groupby("depot_name").agg(
        n_lines_assigned=("line_id", "count"), buses_assigned=("peak_buses", "sum"), night_kwh=("e", "sum"))
    f3 = depots_model.set_index("depot_name")[["latitude", "longitude"]].join(g, how="left").fillna({"n_lines_assigned": 0, "buses_assigned": 0, "night_kwh": 0})
    f3["night_energy_mwh"] = f3.night_kwh / 1000
    f3["peak_mw_unmanaged"] = f3.buses_assigned * CHARGER_KW / 1000
    f3["peak_mw_managed"] = f3.night_energy_mwh / (WINDOW_H * CHG_EFF)
    f3["connection_mw_estimate"] = [CONN[conn_case].get(d, 0.0) for d in f3.index]
    f3["connection_evidence"] = [CONN_EVID.get(conn_case, {}).get(d, "Estimated") for d in f3.index]
    f3["readiness_status"] = [readiness(m, c) for m, c in zip(f3.peak_mw_managed, f3.connection_mw_estimate)]
    return f3.reset_index()

f3 = build_file3(lines, CONNECTION_BASE)
print(f3[["depot_name", "n_lines_assigned", "buses_assigned", "night_energy_mwh", "peak_mw_unmanaged", "peak_mw_managed", "connection_mw_estimate", "readiness_status"]].round(2).to_string(index=False))

# ## 8b. S1 sequence: priority_rank and electrification_year
# Lines already fully zero-emission at 31-Dec-2025 come first (year 2025). The rest are ranked by a transparent score:
# `score = 0.5·norm(CO2 avoided) + 0.3·depot readiness (Ready 1 / Upgrade 0.5 / Critical 0) + 0.2·(1 − share of the line's real bus blocks above range)`.
# Depot-feasible lines come first, then Opportunity, then Not_feasible. Years follow the cumulative S1 delivery profile, so a better rank never gets a later year.


kwh = lines.bus_type.map(KWH_KM); km_yr = lines.daily_km * DAYS_PER_YEAR
lines["co2_avoided_t_year"] = (km_yr * lines.bus_type.map(CNG_KG_KM) * CNG_CO2_KG_PER_KG / 1000
                               - km_yr * kwh / CHG_EFF * GRID_CO2_G_KWH / 1e6)
rd = f3.set_index("depot_name").readiness_status.map({"Ready": 1, "Upgrade": .5, "Critical": 0})
nrm = lambda s: (s - s.min()) / (s.max() - s.min()) if s.max() > s.min() else s * 0
lines["already_ze"] = lines.line_id.isin(ZE_LINES_2025)
print(f"Zero-emission lines at 31-Dec-2025 found in GTFS: {lines.already_ze.sum()} of {len(ZE_LINES_2025)} evidenced "
      f"({int(lines.loc[lines.already_ze, 'peak_buses'].sum())} peak buses) | not running on the reference date: {sorted(ZE_LINES_2025 - set(lines.line_id))}")
lines["score"] = (0.5 * nrm(lines.co2_avoided_t_year) + 0.3 * lines.depot_name.map(rd).fillna(0)
                  + 0.2 * (1 - lines.share_blocks_over_range.fillna(0)))   # easier first: fewer real buses above range (Section 6b)
lines["strat_order"] = lines.charging_strategy.map({"Depot": 0, "Opportunity": 1, "Not_feasible": 2})
lines["depot_order"] = lines.depot_name.map({d: i for i, d in enumerate(DEPOT_SEQUENCE)}).fillna(len(DEPOT_SEQUENCE))
lines = lines.sort_values(["already_ze", "depot_order", "strat_order", "score"], ascending=[False, True, True, False]).reset_index(drop=True)
lines["priority_rank"] = np.arange(1, len(lines) + 1)
todo = ~lines.already_ze
cum_share = lines.loc[todo, "peak_buses"].cumsum() / lines.loc[todo, "peak_buses"].sum()
years = sorted(S1_SHARE_BY_YEAR)
lines.loc[todo, "electrification_year"] = [next(y for y in years if s <= S1_SHARE_BY_YEAR[y] + 1e-9) for s in cum_share]
lines.loc[~todo, "electrification_year"] = 2025
lines.loc[todo, "electrification_year"] = np.maximum(lines.loc[todo, "electrification_year"], lines.loc[todo, "depot_name"].map(DEPOT_EARLIEST_YEAR).fillna(0))
lines["electrification_year"] = lines.electrification_year.cummax().astype(int)   # keeps rank ↔ year consistent (Rule 3)
assert (lines.electrification_year.diff().fillna(0) >= 0).all(), "rank/year inconsistency"
print(lines.groupby("electrification_year").agg(lines=("line_id", "count"), active_buses=("peak_buses", "sum")).to_string())
print(pd.crosstab(lines.depot_name, lines.electrification_year, values=lines.peak_buses, aggfunc="sum").fillna(0).astype(int).to_string())
f3["conversion_year"] = f3.depot_name.map(lines.groupby("depot_name").electrification_year.max())
print(f3[["depot_name", "conversion_year"]].to_string(index=False))

# ## 9. Sensitivities (supplementary — they don't change the mandatory CSVs)
# * **S-RANGE (Rule 2):** average km/bus (File 2) vs **real per-bus blocks** (Section 6b) vs a long-block proxy (a bus covering the full span)
# * **S-CONN (Rule 4):** readiness under two alternative connection hypotheses: planned points × 100 kW × 0.6, and 2025 points only
# * **S-ALLOC:** La Elipa closed (2025 reality) instead of reopened, plus the public depot–line prior


ROAD_FACTOR, IN_SERVICE_SHARE = 1.3, 0.85   # A: road/straight-line ratio; share of span spent in service (rest = layover)
lines["deadhead_km"] = 2 * lines.dist_to_depot_km * ROAD_FACTOR
lines["long_block_km"] = lines.speed_kmh * lines.span_h * IN_SERVICE_SHARE + lines.deadhead_km
lines["exceeds_range_block"] = lines.long_block_km > lines.range_km
lines["exceeds_range_avg_plus_dh"] = (lines.km_per_bus_day + lines.deadhead_km) > lines.range_km
s_range = lines.loc[lines.exceeds_range_block, ["line_id", "bus_type", "km_per_bus_day", "long_block_km", "range_km", "charging_strategy"]].round(0)
print(f"S-RANGE: {lines.exceeds_range_avg_plus_dh.sum()} lines exceed range with average km + deadhead; "
      f"{lines.exceeds_range_block.sum()} lines have a long-block bus above range (need midday top-up or a bus swap)")
print(s_range.sort_values("long_block_km", ascending=False).head(15).to_string(index=False))
s_range_cmp = pd.DataFrame({
    "lines above range": [int((lines.km_per_bus_day > lines.range_km).sum()), int((lines.blocks_over_range > 0).sum()), int(lines.exceeds_range_block.sum())],
    "buses above range": [int(lines.loc[lines.km_per_bus_day > lines.range_km, "peak_buses"].sum()), int(lines.blocks_over_range.sum()), np.nan]},
    index=["File 2 line average (Rule 2)", "Real blocks, GTFS block_id (6b)", "Long-block proxy"])
print("\nS-RANGE comparison"); print(s_range_cmp.to_string())

s_conn = f3[["depot_name", "peak_mw_managed", "connection_mw_estimate", "connection_evidence", "readiness_status"]].rename(
    columns={"connection_mw_estimate": "MW_base", "readiness_status": "status_base"})
for case in ["planned", "existing_2025"]:
    alt = build_file3(lines, case).set_index("depot_name")
    s_conn[f"MW_{case}"] = s_conn.depot_name.map(alt.connection_mw_estimate); s_conn[f"status_{case}"] = s_conn.depot_name.map(alt.readiness_status)
print("\nS-CONN (readiness under alternative connection hypotheses)"); print(s_conn.round(2).to_string(index=False))

alt_depots = DEPOTS[DEPOTS.depot_name != "La Elipa"].copy() if LA_ELIPA_MODE == "future_open" else DEPOTS.copy()
if LA_ELIPA_MODE == "future_open": alt_depots.loc[alt_depots.depot_name == "Fuencarral", "capacity_buses"] += 315   # 2022 transfer
a2, _ = allocate(lines, alt_depots, DEPOT_OVERRIDES, None, reserve=r_prelim)
a3, _ = allocate(lines, depots_model, DEPOT_OVERRIDES, DEPOT_PRIOR, reserve=r_prelim)
s_alloc = pd.DataFrame({"base": lines.groupby("depot_name").peak_buses.sum(),
                        "La Elipa switched": lines.set_index("line_id").peak_buses.groupby(a2).sum(),
                        "with public prior": lines.set_index("line_id").peak_buses.groupby(a3).sum()}).fillna(0).astype(int)
print("\nS-ALLOC (active buses per depot)"); print(s_alloc.to_string())
print(f"Lines changing depot when La Elipa is switched: {(lines.set_index('line_id').depot_name != a2).sum()}")

# ## 10. Write File_2.csv and File_3.csv, then read them back and check (Rule 3)


F2_COLS = ["line_id", "daily_km", "peak_buses", "km_per_bus_day", "bus_type", "energy_kwh_bus_day", "charging_strategy",
           "depot_name", "priority_rank", "electrification_year", "co2_avoided_t_year"]
F3_COLS = ["depot_name", "latitude", "longitude", "n_lines_assigned", "buses_assigned", "night_energy_mwh", "peak_mw_unmanaged",
           "peak_mw_managed", "connection_mw_estimate", "connection_evidence", "readiness_status", "conversion_year"]
f2 = lines[F2_COLS].copy()
for c, n in [("daily_km", 2), ("km_per_bus_day", 2), ("energy_kwh_bus_day", 2), ("co2_avoided_t_year", 2)]: f2[c] = f2[c].round(n)
f3_out = f3.copy()
if LA_ELIPA_MODE == "closed": print("!! La Elipa is not in File 3 in 'closed' mode. The brief expects all five centres, so submit the 'future_open' run.")
for c in ["n_lines_assigned", "buses_assigned"]: f3_out[c] = f3_out[c].astype(int)
for c in ["night_energy_mwh", "peak_mw_unmanaged", "peak_mw_managed", "connection_mw_estimate"]: f3_out[c] = f3_out[c].round(3)
f3_out["latitude"], f3_out["longitude"] = f3_out.latitude.round(6), f3_out.longitude.round(6)
f3_out["conversion_year"] = f3_out.conversion_year.astype("Int64")
f2.to_csv(f"{OUT_DIR}/File_2.csv", index=False, encoding="utf-8")
f3_out[F3_COLS].to_csv(f"{OUT_DIR}/File_3.csv", index=False, encoding="utf-8")
lines.to_csv(f"{OUT_DIR}/lines_full_model.csv", index=False)   # supplementary, for the report and BI (not evaluated)

F2r, F3r = pd.read_csv(f"{OUT_DIR}/File_2.csv", dtype={"line_id": str}), pd.read_csv(f"{OUT_DIR}/File_3.csv")
for name, df in [("File_2.csv", F2r), ("File_3.csv", F3r)]:
    print(f"\n===== {name}: {df.shape[0]} rows × {df.shape[1]} cols ====="); print(df.dtypes.to_string()); print(df.head(10).to_string(index=False))

chk = {}
chk["F2 one row per active GTFS line"] = len(F2r) == lines.line_id.nunique() and F2r.line_id.is_unique
chk["F2 priority_rank unique 1..N"] = sorted(F2r.priority_rank) == list(range(1, len(F2r) + 1))
chk["F2 rank consistent with year"] = (F2r.sort_values("priority_rank").electrification_year.diff().fillna(0) >= 0).all()
chk["F2 years within 2025-2030"] = F2r.electrification_year.between(2025, 2030).all()
chk["F2 Depot iff km/bus <= range"] = ((F2r.charging_strategy == "Depot") == (F2r.km_per_bus_day <= F2r.bus_type.map(RANGE_KM))).all()
chk["F2 depot names all in F3"] = set(F2r.depot_name) <= set(F3r.depot_name)
g = F2r.assign(e=F2r.peak_buses * F2r.energy_kwh_bus_day / 1000).groupby("depot_name")
rep = F3r.set_index("depot_name")
chk["F3 n_lines reproducible"] = (g.line_id.count().reindex(rep.index, fill_value=0) == rep.n_lines_assigned).all()
chk["F3 buses_assigned = Σ peak_buses"] = (g.peak_buses.sum().reindex(rep.index, fill_value=0) == rep.buses_assigned).all()
chk["F3 night_energy reproducible (±0.01)"] = np.allclose(g.e.sum().reindex(rep.index, fill_value=0), rep.night_energy_mwh, atol=0.01)
chk["F3 managed = energy/(7*0.9)"] = np.allclose(rep.night_energy_mwh / (WINDOW_H * CHG_EFF), rep.peak_mw_managed, atol=0.002)
chk["F3 conversion_year = max line year"] = (g.electrification_year.max().reindex(rep.index).fillna(-1) == rep.conversion_year.fillna(-1)).all()
chk["F3 readiness follows Rule 4"] = all(readiness(m, c) == s for m, c, s in zip(rep.peak_mw_managed, rep.connection_mw_estimate, rep.readiness_status))
print("\nFor File 1 (benchmark teammate): Madrid daily_bus_km =", round(F2r.daily_km.sum(), 2), "| n_bus_lines =", len(F2r), "| reference_date =", REFERENCE_DATE)
for k, v in chk.items(): print(f"{'PASS' if v else 'FAIL'}  {k}")
assert all(chk.values()), "Fix failing checks before submission"

# ## 11. Map views (i) and (ii): interactive HTML and a static capture
# (i) routes coloured by charging strategy (a layer toggle switches to electrification year). (ii) depots sized by `buses_assigned`, coloured by readiness, with managed MW, connection estimate and `connection_evidence` in the tooltip.


# one representative shape per line (longest active shape)
rep_shape = tk.groupby(["line_id", "shape_id"]).trip_km.max().reset_index().sort_values("trip_km").groupby("line_id").tail(1) if "shape_id" in tk else pd.DataFrame()
geo_lines = []
for _, r in rep_shape.iterrows():
    pts = sh.loc[sh.shape_id == r.shape_id, ["shape_pt_lat", "shape_pt_lon"]].values.tolist()
    lr = F2r.set_index("line_id").loc[r.line_id]
    geo_lines.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[lo, la] for la, lo in pts]},
                      "properties": {"line_id": r.line_id, **{k: (v.item() if hasattr(v, "item") else v) for k, v in lr.items()}}})
with open(f"{OUT_DIR}/lines_views_i.geojson", "w") as f: json.dump({"type": "FeatureCollection", "features": geo_lines}, f)
STRAT_COL = {"Depot": "#2b8cbe", "Opportunity": "#f39c12", "Not_feasible": "#7f0000"}
YEAR_COL = {2025: "#1a9850", 2026: "#66bd63", 2027: "#a6d96a", 2028: "#fdae61", 2029: "#f46d43", 2030: "#d73027"}
READY_COL = {"Ready": "#2ca25f", "Upgrade": "#f0a202", "Critical": "#d7301f"}
FIX_COL = {"Depot only": "#2b8cbe", "Midday depot top-up": "#74c476", "Mixed": "#74c476", "Terminal opportunity": "#f39c12", "Bus swap needed": "#7f0000"}

LABEL_POS = {"Fuencarral": (-25, 45, "right"), "Sanchinarro": (25, 45, "left"), "La Elipa": (30, 0, "left"),
             "Carabanchel": (-30, -40, "right"), "Entrevías": (30, -40, "left")}   # label offsets (points) so no label covers a depot
fig, axes = plt.subplots(1, 2, figsize=(16, 8))
for ax, field, pal, title in [(axes[0], "charging_strategy", STRAT_COL, "(i) Lines by charging strategy"),
                              (axes[1], "electrification_year", YEAR_COL, "(i) Lines by S1 electrification year + (ii) depots")]:
    for ftr in geo_lines:
        xy = np.array(ftr["geometry"]["coordinates"]); ax.plot(xy[:, 0], xy[:, 1], color=pal.get(ftr["properties"][field], "grey"), lw=1.2, alpha=.8)
    for _, d in F3r.iterrows():
        ax.scatter(d.longitude, d.latitude, s=60 + d.buses_assigned, c=READY_COL[d.readiness_status], edgecolor="k", zorder=5)
        dx, dy, ha = LABEL_POS.get(d.depot_name, (10, 10, "left"))
        ax.annotate(f"{d.depot_name}\n{d.buses_assigned} buses · {d.peak_mw_managed:.1f}/{d.connection_mw_estimate:.1f} MW (managed/connection)\n{d.readiness_status} · connection {d.connection_evidence}",
                    (d.longitude, d.latitude), fontsize=7.5, xytext=(dx, dy), textcoords="offset points", ha=ha, va="center", zorder=6,
                    bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="0.5", alpha=0.92), arrowprops=dict(arrowstyle="-", color="0.4", lw=0.8))
    from matplotlib.lines import Line2D
    h = [Line2D([0], [0], color=c, lw=3, label=str(k)) for k, c in pal.items()] + [Line2D([0], [0], marker="o", color="w", markerfacecolor=c, markeredgecolor="k", ms=9, label=f"Depot {k}") for k, c in READY_COL.items()]
    ax.legend(handles=h, fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.01), ncol=3, title="Readiness is INDICATIVE (connection Evidenced or Estimated, see label), not a utility offer", title_fontsize=7)
    ax.set_title(title); ax.set_aspect(1 / np.cos(np.radians(40.42))); ax.set_xticks([]); ax.set_yticks([])
plt.tight_layout(); plt.savefig(f"{OUT_DIR}/map_views_i_ii_static.png", dpi=160, bbox_inches="tight"); plt.show()

try:
    import folium
    # Basemaps that need no API key (CARTO now requires one). The jury only needs internet to see the tiles.
    mp = folium.Map(location=[40.42, -3.70], zoom_start=11, tiles=None)
    folium.TileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
                     attr="Tiles © Esri — Esri, HERE, Garmin, © OpenStreetMap contributors", name="Light grey (Esri)", max_zoom=16).add_to(mp)
    folium.TileLayer("OpenStreetMap", name="OpenStreetMap", show=False).add_to(mp)
    BLK = {r.line_id: f"{int(r.blocks_over_range)}/{int(r.n_blocks)} ({r.block_fix})" for r in lines.itertuples() if pd.notna(r.n_blocks)}
    for ftr in geo_lines: ftr["properties"]["block_fix"] = lines.set_index("line_id").block_fix.get(ftr["properties"]["line_id"], "n/a")
    for field, pal, nm, show in [("charging_strategy", STRAT_COL, "(i) Charging strategy", True), ("electrification_year", YEAR_COL, "(i) S1 electrification year", False),
                                 ("block_fix", FIX_COL, "(i) Real bus duties vs range (block_id)", False)]:
        fg = folium.FeatureGroup(name=nm, show=show)
        for ftr in geo_lines:
            p = ftr["properties"]
            folium.PolyLine([[la, lo] for lo, la in ftr["geometry"]["coordinates"]], color=pal.get(p[field], "grey"), weight=3, opacity=.8,
                            tooltip=f"Line {p['line_id']} · {p['charging_strategy']} · {p['km_per_bus_day']:.0f} km/bus (avg) · {p['peak_buses']} buses · "
                                    f"{p['depot_name']} · S1 {p['electrification_year']} · real buses above range: {BLK.get(p['line_id'], '—')}").add_to(fg)
        fg.add_to(mp)
    fd = folium.FeatureGroup(name="(ii) Depots")
    for _, d in F3r.iterrows():
        folium.CircleMarker([d.latitude, d.longitude], radius=6 + d.buses_assigned ** .5, color="black", fill=True, fill_color=READY_COL[d.readiness_status], fill_opacity=.9,
            tooltip=folium.Tooltip(f"<b>{d.depot_name}</b><br>{d.n_lines_assigned} lines · {d.buses_assigned} active buses<br>Night energy {d.night_energy_mwh:.1f} MWh<br>"
                                   f"Managed {d.peak_mw_managed:.2f} MW · Unmanaged {d.peak_mw_unmanaged:.1f} MW<br>Connection {d.connection_mw_estimate:.2f} MW "
                                   f"(<b>{d.connection_evidence}</b>: {CONNECTION_EVIDENCE.get(d.depot_name, ('', '', ''))[2]})<br>Readiness: <b>{d.readiness_status}</b> (indicative)<br>Conversion year (S1): {d.conversion_year}")).add_to(fd)
    fd.add_to(mp); folium.LayerControl(collapsed=False).add_to(mp)
    mp.get_root().html.add_child(folium.Element('<div style="position:fixed;bottom:20px;left:20px;z-index:999;background:white;padding:8px;font-size:12px;border:1px solid #999">'
        '<b>Lines</b>: <span style="color:#2b8cbe">■ Depot</span> <span style="color:#f39c12">■ Opportunity</span> <span style="color:#7f0000">■ Not feasible</span><br>'
        '<b>Depots</b>: <span style="color:#2ca25f">● Ready</span> <span style="color:#f0a202">● Upgrade</span> <span style="color:#d7301f">● Critical</span><br>'
        'Connection MW: <b>Evidenced</b> = public figure; <b>Estimated</b> = proxy. Readiness is indicative, not a utility approval</div>'))
    mp.save(f"{OUT_DIR}/map_views_i_ii.html"); print("Saved interactive map →", f"{OUT_DIR}/map_views_i_ii.html")
    display(mp)
except ImportError:
    print("folium not installed: `pip install folium` (static map saved above)")

# ## 12. Summary for the Analytical Report
# These printed tables are what you paste or summarise in the report and its annexes.
