# Generated from: File_1_European_Benchmark_Brussels_Berlin_Helsinki.ipynb
# Converted at: 2026-12-20T13:35:21.313Z
# Next step (optional): refactor into modules & generate tests with RunCell
# Quick start: pip install runcell

# There are multiple .txt and .zip files necessary to fully execute this notebook, they are in our google drive file. If necessary, please request the files from us directly to run the code, but the results are correct on their own.


# ==============================================================================
# STEP 1: LOAD AND ANALYZE BRUSSELS (STIB) GTFS DATA
# ==============================================================================

import pandas as pd
import numpy as np
import zipfile
import io
import os
import math
from datetime import datetime, date

from google.colab import drive
drive.mount('/content/drive')

# Configure pandas to display all columns clearly during presentation
pd.set_option('display.max_columns', None)
pd.set_option('display.width', 160)

# Path to Brussels GTFS ZIP file in Google Drive
gtfs_brussels_path = '/content/drive/MyDrive/Datathlon/Objective_2/Datathon_Info_European_Benchmark_Citites/gtfs.zip'

# Load GTFS text files from zip archive directly into Pandas DataFrames
zfb = zipfile.ZipFile(gtfs_brussels_path)
agency = pd.read_csv(zfb.open('agency.txt'))
routes = pd.read_csv(zfb.open('routes.txt'))
trips = pd.read_csv(zfb.open('trips.txt'))
calendar = pd.read_csv(zfb.open('calendar.txt'))
calendar_dates = pd.read_csv(zfb.open('calendar_dates.txt'))
stop_times = pd.read_csv(zfb.open('stop_times.txt'))
shapes = pd.read_csv(zfb.open('shapes.txt'))
stops = pd.read_csv(zfb.open('stops.txt'))
feed_info = pd.read_csv(zfb.open('feed_info.txt'))

# Print shape metrics to verify file ingestion integrity
print('agency:', agency.shape)
print('routes:', routes.shape)
print('trips:', trips.shape)
print('calendar:', calendar.shape)
print('calendar_dates:', calendar_dates.shape)
print('stop_times:', stop_times.shape)
print('shapes:', shapes.shape)
print('stops:', stops.shape)
print('feed_info:', feed_info.shape)

agency.head()

# Mount Google Drive to read dataset assets
from google.colab import drive
drive.mount('/content/drive')

# Extract metadata details about agency & GTFS schedule validity windows
operator = agency.loc[0, 'agency_name']
agency_url = agency.loc[0, 'agency_url']
agency_timezone = agency.loc[0, 'agency_timezone']
feed_start = int(feed_info.loc[0, 'feed_start_date'])
feed_end = int(feed_info.loc[0, 'feed_end_date'])
feed_version = str(feed_info.loc[0, 'feed_version'])

print('operator:', operator)
print('agency_url:', agency_url)
print('timezone:', agency_timezone)
print('feed version:', feed_version)
print('feed window:', feed_start, 'to', feed_end)

# Define the uniform benchmark reference date (Wednesday, Nov 18, 2026)
reference_date = '2026-11-18'
reference_yyyymmdd = int(reference_date.replace('-', ''))

print('reference_date:', reference_date)

# Step 1.1: Build the set of active services running on our target weekday
ref_dt = pd.Timestamp(reference_date)
weekday_col = ['monday','tuesday','wednesday','thursday','friday','saturday','sunday'][ref_dt.dayofweek]

cal = calendar.copy()
cal['start_date'] = pd.to_datetime(cal['start_date'].astype(str))
cal['end_date'] = pd.to_datetime(cal['end_date'].astype(str))
active_cal = cal[(cal['start_date'] <= ref_dt) & (cal['end_date'] >= ref_dt) & (cal[weekday_col] == 1)]
active_service_ids = set(active_cal['service_id'].astype(str))

# Apply custom date inclusions/exclusions from calendar_dates
cd = calendar_dates.copy()
cd['date'] = pd.to_datetime(cd['date'].astype(str))
adds = set(cd[(cd['date'] == ref_dt) & (cd['exception_type'] == 1)]['service_id'].astype(str))
removes = set(cd[(cd['date'] == ref_dt) & (cd['exception_type'] == 2)]['service_id'].astype(str))
active_service_ids = (active_service_ids | adds) - removes

print('weekday column:', weekday_col)
print('active services:', len(active_service_ids))

# Step 1.2: Filter dataset down to bus routes only (route_type = 3)
bus_routes = routes[routes['route_type'] == 3].copy()
bus_route_ids = set(bus_routes['route_id'].astype(str))
bus_trips = trips[trips['route_id'].astype(str).isin(bus_route_ids) & trips['service_id'].astype(str).isin(active_service_ids)].copy()

print('bus routes:', bus_routes.shape[0])
print('active bus trips:', bus_trips.shape[0])
bus_routes[['route_id','route_short_name','route_long_name']].head(10)

# Step 1.3: Count unique lines and compute planned operating distances
n_bus_lines = bus_routes['route_id'].nunique()
print('n_bus_lines =', n_bus_lines)

# Extract route physical lengths from geometric shapes
shape_lengths = shapes.sort_values(['shape_id','shape_pt_sequence']).groupby('shape_id')['shape_dist_traveled'].max().reset_index()
shape_lengths = shape_lengths.rename(columns={'shape_dist_traveled':'route_km_oneway'})

# Match active scheduled bus trips with mapped route shapes
trip_lengths = bus_trips[['trip_id','route_id','shape_id']].merge(shape_lengths, on='shape_id', how='left')
print('missing route lengths:', trip_lengths['route_km_oneway'].isna().sum())

# Calculate final total planned daily operating bus kilometers
daily_bus_km = trip_lengths['route_km_oneway'].sum(skipna=True)
print('daily_bus_km =', round(daily_bus_km, 2))
energy_full_bev_mwh_day = float(daily_bus_km * 1.30 / 1000)
#Battery energy, before charging losses. The same 1.30 kWh/km factor applies to all cities

# Step 1.4: Define key local fleet metrics for Brussels
fleet_total = 850
ze_fleet = 93
fleet_data_year = 2025
ze_target_year = 2035
charging_model = 'mixed'
grid_co2_g_kwh = float(121.5) # The midpoint of the range provided. Average national electricity generation CO2 factor for 2025 (or latest complete year available),  sourced from https://www.nowtricity.com/country/belgium/

# Calculate electric share percentage in total active fleet
ze_share_pct = round(100 * ze_fleet / fleet_total, 1)

print('fleet_total:', fleet_total)
print('ze_fleet:', ze_fleet)
print('ze_share_pct:', ze_share_pct)

# Compile original data references for transparency
source_urls = '; '.join([
    'https://data.belgianmobility.io/en/data.html?agency=stibmivb',
    'https://www.stib-mivb.be/index.htm?l=fr',
    'https://www.stib-mivb.be/about-stib-mivb/discover-our-network-and-vehicles',
    'https://www.nowtricity.com/country/belgium/',
])

# Assemble consolidated city metrics row for File 1
brussels_row = pd.DataFrame([{
    'city': 'Brussels',
    'operator': operator,
    'reference_date': reference_date,
    'n_bus_lines': int(n_bus_lines),
    'daily_bus_km': round(float(daily_bus_km), 2),
    'fleet_total': fleet_total,
    'ze_fleet': ze_fleet,
    'ze_share_pct': ze_share_pct,
    'fleet_data_year': fleet_data_year,
    'ze_target_year': ze_target_year,
    'charging_model': charging_model,
    'energy_full_bev_mwh_day': energy_full_bev_mwh_day,
    'grid_co2_g_kwh': grid_co2_g_kwh,
    'source_urls': source_urls
}])

brussels_row

# Export Brussels data row as standard baseline CSV
output_path = '/content/File_1_Brussels.csv'
brussels_row.to_csv(output_path, index=False)
print('saved to', output_path)

# Read back verification step to ensure schema alignment
check = pd.read_csv(output_path)
print(check.dtypes)
print(check.head().to_string(index=False))

# Path to the Helsinki HSL GTFS zip on your Drive
gtfs_helsinki_path = '/content/drive/MyDrive/Datathlon/Objective_2/Datathon_Info_European_Benchmark_Citites/hsl.zip'

zfh = zipfile.ZipFile(gtfs_helsinki_path)
print('Files inside zip:', zfh.namelist())

agency = pd.read_csv(zfh.open('agency.txt'))
routes = pd.read_csv(zfh.open('routes.txt'))
trips = pd.read_csv(zfh.open('trips.txt'))
calendar = pd.read_csv(zfh.open('calendar.txt'))
calendar_dates = pd.read_csv(zfh.open('calendar_dates.txt'))
stop_times = pd.read_csv(zfh.open('stop_times.txt'))
shapes = pd.read_csv(zfh.open('shapes.txt'))
stops = pd.read_csv(zfh.open('stops.txt'))

# feed_info may exist
try:
    feed_info = pd.read_csv(zfh.open('feed_info.txt'))
    print('feed_info:', feed_info.shape)
except:
    feed_info = None
    print('feed_info: not found')

print('agency:', agency.shape)
print('routes:', routes.shape)
print('trips:', trips.shape)
print('calendar:', calendar.shape)
print('calendar_dates:', calendar_dates.shape)
print('stop_times:', stop_times.shape)
print('shapes:', shapes.shape)
print('stops:', stops.shape)

agency

# Helsinki operator info
operator = agency.loc[0, 'agency_name']
agency_url = agency.loc[0, 'agency_url']
agency_timezone = agency.loc[0, 'agency_timezone']

if feed_info is not None:
    feed_start = str(feed_info.loc[0, 'feed_start_date'])
    feed_end = str(feed_info.loc[0, 'feed_end_date'])
    print('feed window:', feed_start, 'to', feed_end)

print('operator:', operator)
print('agency_url:', agency_url)
print('timezone:', agency_timezone)
# Reference date — Wednesday inside feed validity, non-holiday
reference_date = '2026-11-18'
reference_yyyymmdd = int(reference_date.replace('-', ''))

print('reference_date:', reference_date)

# Build the active-service set for the selected date
ref_dt = pd.Timestamp(reference_date)
weekday_col = ['monday','tuesday','wednesday','thursday','friday','saturday','sunday'][ref_dt.dayofweek]

cal = calendar.copy()
cal['start_date'] = pd.to_datetime(cal['start_date'].astype(str))
cal['end_date'] = pd.to_datetime(cal['end_date'].astype(str))
active_cal = cal[(cal['start_date'] <= ref_dt) & (cal['end_date'] >= ref_dt) & (cal[weekday_col] == 1)]
active_service_ids = set(active_cal['service_id'].astype(str))

# apply calendar_dates exceptions
cd = calendar_dates.copy()
cd['date'] = pd.to_datetime(cd['date'].astype(str))
adds = set(cd[(cd['date'] == ref_dt) & (cd['exception_type'] == 1)]['service_id'].astype(str))
removes = set(cd[(cd['date'] == ref_dt) & (cd['exception_type'] == 2)]['service_id'].astype(str))
active_service_ids = (active_service_ids | adds) - removes

print('weekday column:', weekday_col)
print('active services:', len(active_service_ids))
# Check route_type values to find bus routes
print('route_type values:', routes['route_type'].unique())
print()

# In standard GTFS: route_type 3 = Bus
# HSL may also use extended types (700-series = Bus in extended GTFS)
# Filter for bus routes
bus_mask = routes['route_type'].isin([3, 700, 701, 702, 703, 704])
bus_routes = routes[bus_mask].copy()
bus_route_ids = set(bus_routes['route_id'].astype(str))

bus_trips = trips[
    trips['route_id'].astype(str).isin(bus_route_ids) &
    trips['service_id'].astype(str).isin(active_service_ids)
].copy()

print('bus routes:', bus_routes.shape[0])
print('active bus trips:', bus_trips.shape[0])
bus_routes[['route_id','route_short_name','route_long_name','route_type']].head(10)
# Number of bus lines
n_bus_lines = bus_routes[bus_routes['route_id'].astype(str).isin(
    set(bus_trips['route_id'].astype(str))
)]['route_id'].nunique()
print('n_bus_lines =', n_bus_lines)
# Build route lengths from shapes.txt
# Check if shape_dist_traveled exists
print('shapes columns:', shapes.columns.tolist())

if 'shape_dist_traveled' in shapes.columns and shapes['shape_dist_traveled'].notna().any():
    # Use shape_dist_traveled directly
    shape_lengths = (
        shapes.sort_values(['shape_id','shape_pt_sequence'])
        .groupby('shape_id')['shape_dist_traveled']
        .max()
        .reset_index()
    )
    # Check units — could be meters or km
    median_val = shape_lengths['shape_dist_traveled'].median()
    if median_val > 1000:
        # likely meters, convert to km
        shape_lengths['route_km_oneway'] = shape_lengths['shape_dist_traveled'] / 1000.0
        print('shape_dist_traveled appears to be in meters, converted to km')
    else:
        shape_lengths['route_km_oneway'] = shape_lengths['shape_dist_traveled']
        print('shape_dist_traveled appears to be in km')
    print('Method: shape_dist_traveled')
else:
    # Fallback: compute from shape point coordinates using haversine
    def haversine_km(lat1, lon1, lat2, lon2):
        R = 6371.0
        lat1 = np.radians(lat1.astype(float))
        lon1 = np.radians(lon1.astype(float))
        lat2 = np.radians(lat2.astype(float))
        lon2 = np.radians(lon2.astype(float))
        dlat = lat2 - lat1
        dlon = lon2 - lon1
        a = np.sin(dlat/2)**2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon/2)**2
        return 2 * R * np.arcsin(np.sqrt(a))

    sh = shapes.sort_values(['shape_id', 'shape_pt_sequence']).copy()
    sh['next_lat'] = sh.groupby('shape_id')['shape_pt_lat'].shift(-1)
    sh['next_lon'] = sh.groupby('shape_id')['shape_pt_lon'].shift(-1)
    seg = sh.dropna(subset=['next_lat', 'next_lon']).copy()
    seg['seg_km'] = haversine_km(
        seg['shape_pt_lat'].values, seg['shape_pt_lon'].values,
        seg['next_lat'].values, seg['next_lon'].values
    )
    shape_lengths = seg.groupby('shape_id', as_index=False)['seg_km'].sum()
    shape_lengths = shape_lengths.rename(columns={'seg_km': 'route_km_oneway'})
    print('Method: haversine from shape coordinates')

print('shape_lengths sample:')
print(shape_lengths.head())
print('median route km:', round(shape_lengths['route_km_oneway'].median(), 2))
# Join trips to route lengths
trip_lengths = bus_trips[['trip_id','route_id','shape_id']].merge(shape_lengths[['shape_id','route_km_oneway']], on='shape_id', how='left')
print('missing route lengths:', trip_lengths['route_km_oneway'].isna().sum())

# Daily bus km as in-service km per trip occurrence
daily_bus_km = trip_lengths['route_km_oneway'].sum(skipna=True)
print('daily_bus_km =', round(daily_bus_km, 2))
energy_full_bev_mwh_day = float(daily_bus_km * 1.30 / 1000) #Battery energy, before charging losses. The same 1.30 kWh/km factor applies to all cities
# Fleet data from official HSL sources
# 2024: ~120 new e-buses added, e-buses now ~42% of fleet km
# ccording to HSL's electric bus initiative, the authority aims for all regional public transport to produce zero emissions by 2035.
#Approximately half of HSL's procured bus services (around 650 vehicles) were already operating as electric buses as of 2025.
# Estimated total fleet ~1400, electric ~650
# Source: hsl.fi, Helsinki City Environmental Report 2024 the sources are all down below.

fleet_total = 1400
ze_fleet = 465
fleet_data_year = 2025
ze_target_year = 2035
charging_model = 'Depot'
grid_co2_g_kwh = float(57.5) # The midpoint of the range provided. Average national electricity generation CO2 factor for 2025 (or latest complete year available),  sourced from https://www.fingrid.fi/en/electricity-market-information/real-time-co2-emissions-estimate/ the national grid provider
ze_share_pct = round(100 * ze_fleet / fleet_total, 1)

print('fleet_total:', fleet_total)
print('ze_fleet:', ze_fleet)
print('ze_share_pct:', ze_share_pct)
source_urls = '; '.join([
    'https://www.hsl.fi/en/hsl/open-data',
    'https://www.hsl.fi/en/hsl/responsibility/carbon-neutral-public-transport',
    'https://ilmasto.hel.fi/en/mitigation/transport/sustainable-public-transport/',
    'https://www.hel.fi/static/julkaisut/talous-strategia-hallinto/environmental-report-2024.pdf',
    'https://www.hsl.fi/en/hsl/electric-buses',
    'https://www.fingrid.fi/en/electricity-market-information/real-time-co2-emissions-estimate/',
])

helsinki_row = pd.DataFrame([{
    'city': 'Helsinki',
    'operator': operator,
    'reference_date': reference_date,
    'n_bus_lines': int(n_bus_lines),
    'daily_bus_km': round(float(daily_bus_km), 2),
    'fleet_total': fleet_total,
    'ze_fleet': ze_fleet,
    'ze_share_pct': ze_share_pct,
    'fleet_data_year': fleet_data_year,
    'ze_target_year': ze_target_year,
    'charging_model': charging_model,
    'energy_full_bev_mwh_day': energy_full_bev_mwh_day,
    'grid_co2_g_kwh': grid_co2_g_kwh,
    'source_urls': source_urls
}])

helsinki_row

from google.colab import drive
drive.mount('/content/drive')

# ==============================================================================
# STEP 3: LOAD AND ANALYZE BERLIN (BVG) GTFS DATA
# ==============================================================================

import pandas as pd
import numpy as np
import os

pd.set_option('display.max_columns', None)
pd.set_option('display.width', 160)

# Define variables and parameters for Berlin analysis
zfd_city = 'Berlin'
zfd_city_code = 'zfd'
zfd_reference_date = '2026-11-18'  # Uniform benchmark Wednesday reference

# Relative path points to Berlin's individual text elements in Drive folder
zfd_agency_path = '/content/drive/MyDrive/Datathlon/Objective_2/Datathon_Info_European_Benchmark_Citites/agency.txt'
zfd_routes_path = '/content/drive/MyDrive/Datathlon/Objective_2/Datathon_Info_European_Benchmark_Citites/routes.txt'
zfd_calendar_path = '/content/drive/MyDrive/Datathlon/Objective_2/Datathon_Info_European_Benchmark_Citites/calendar.txt'
zfd_calendar_dates_path = '/content/drive/MyDrive/Datathlon/Objective_2/Datathon_Info_European_Benchmark_Citites/calendar_dates.txt'
zfd_trips_path = '/content/drive/MyDrive/Datathlon/Objective_2/Datathon_Info_European_Benchmark_Citites/trips.txt'
zfd_shapes_path = '/content/drive/MyDrive/Datathlon/Objective_2/Datathon_Info_European_Benchmark_Citites/shapes.txt'
zfd_stop_times_path = '/content/drive/MyDrive/Datathlon/Objective_2/Datathon_Info_European_Benchmark_Citites/stop_times.txt'
zfd_stops_path = '/content/drive/MyDrive/Datathlon/Objective_2/Datathon_Info_European_Benchmark_Citites/stops.txt'

# Official online reference links for BVG transit data
zfd_source_urls = [
    'https://unternehmen.vbb.de/en/digital-services/datasets/',
    'https://unternehmen.vbb.de/gtfs',
    'https://carbonrecycling.co.uk/emission-factors/electricity/germany',
]

print('Berlin code:', zfd_city_code)
print('Reference date:', zfd_reference_date)

from google.colab import drive
drive.mount('/content/drive')

# ------------------------------------------------------------------------------
# 2.1) Read raw GTFS files for Berlin
# ------------------------------------------------------------------------------
agency = pd.read_csv(zfd_agency_path)
routes = pd.read_csv(zfd_routes_path)
calendar = pd.read_csv(zfd_calendar_path)
calendar_dates = pd.read_csv(zfd_calendar_dates_path)
shapes = pd.read_csv(zfd_shapes_path)
bus_trips = pd.read_csv(zfd_trips_path)
stop_times = pd.read_csv(zfd_stop_times_path)
stops = pd.read_csv(zfd_stops_path)

# Isolate transit operator metadata for Berliner Verkehrsbetriebe
zfd_operator = agency.loc[agency['agency_name'].eq('Berliner Verkehrsbetriebe'), 'agency_name'].iloc[0]
zfd_agency_url = agency.loc[agency['agency_name'].eq('Berliner Verkehrsbetriebe'), 'agency_url'].iloc[0]

# Extract route count proxies for initial evaluation checking
zfd_n_bus_lines = int(routes[(routes['agency_id'] == 796) & (routes['route_type'] == 700)]['route_id'].nunique())

print('Operator:', zfd_operator)
print('Agency URL:', zfd_agency_url)
print('Bus-line proxy count:', zfd_n_bus_lines)
print('Calendar coverage:')
print(calendar[['start_date', 'end_date']].head(3).to_string(index=False))

# Define Earth curvature Haversine formula to compute distance from lat/lon
def haversine_km(lat1, lon1, lat2, lon2):
    R = 6371.0
    lat1 = np.radians(lat1.astype(float))
    lon1 = np.radians(lon1.astype(float))
    lat2 = np.radians(lat2.astype(float))
    lon2 = np.radians(lon2.astype(float))
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = np.sin(dlat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    return 2 * R * np.arcsin(np.sqrt(a))

# ------------------------------------------------------------------------------
# 2.2) Filter Active Services on the Selected Reference Date
# ------------------------------------------------------------------------------
ref_date = pd.Timestamp(zfd_reference_date)
dow = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"][ref_date.dayofweek]
date_str = ref_date.strftime("%Y%m%d")

calendar = calendar.copy()
calendar["start_date"] = calendar["start_date"].astype(str)
calendar["end_date"] = calendar["end_date"].astype(str)

active_services = set(
    calendar.loc[
        (calendar["start_date"] <= date_str) &
        (calendar["end_date"] >= date_str) &
        (calendar[dow] == 1),
        "service_id"
    ].astype(str)
)

# Adjust for calendar exceptions (add/remove active calendar days)
if 'calendar_dates' in globals() and calendar_dates is not None and len(calendar_dates) > 0:
    cd = calendar_dates.copy()
    cd["date"] = cd["date"].astype(str)
    added = set(cd.loc[(cd["date"] == date_str) & (cd["exception_type"].astype(int) == 1), "service_id"].astype(str))
    removed = set(cd.loc[(cd["date"] == date_str) & (cd["exception_type"].astype(int) == 2), "service_id"].astype(str))
    active_services = (active_services | added) - removed

print("Active service_ids:", len(active_services))

# ------------------------------------------------------------------------------
# 2.3) Filter routes and trips to BVG Berlin Bus systems only
# ------------------------------------------------------------------------------
bvg_agency_row = agency[agency["agency_name"].str.contains("Berliner Verkehrsbetriebe", case=False, na=False)]
if len(bvg_agency_row) > 0:
    bvg_actual_agency_ids = bvg_agency_row["agency_id"].astype(str).tolist()
else:
    bvg_actual_agency_ids = ["246", "796"]

routes = routes.copy()
routes["agency_id"] = routes["agency_id"].astype(str)
routes["route_type"] = routes["route_type"].astype(str)

bvg_routes = routes[
    routes["agency_id"].isin(bvg_actual_agency_ids) &
    routes["route_type"].isin(["3", "700"])
].copy()

trips = bus_trips.copy()
trips["service_id"] = trips["service_id"].astype(str)
trips["route_id"] = trips["route_id"].astype(str)
trips["trip_id"] = trips["trip_id"].astype(str)

active_trips = trips[trips["service_id"].isin(active_services)].copy()
active_bvg_trips = active_trips.merge(
    bvg_routes[["route_id", "route_short_name", "route_long_name"]],
    on="route_id",
    how="inner"
).copy()

line_col = "route_short_name" if "route_short_name" in active_bvg_trips.columns else "route_id"
active_bvg_trips[line_col] = active_bvg_trips[line_col].fillna(active_bvg_trips["route_id"]).astype(str)
n_bus_lines = active_bvg_trips[line_col].nunique()

# ------------------------------------------------------------------------------
# 2.4) Compute physical trip lengths from shapes or fallback coordinate formulas
# ------------------------------------------------------------------------------
shapes = shapes.copy()
shapes["shape_id"] = shapes["shape_id"].astype(str)
sh = shapes.sort_values(["shape_id", "shape_pt_sequence"]).copy()
sh["next_lat"] = sh.groupby("shape_id")["shape_pt_lat"].shift(-1)
sh["next_lon"] = sh.groupby("shape_id")["shape_pt_lon"].shift(-1)
segments = sh.dropna(subset=["next_lat", "next_lon"]).copy()
segments["seg_km"] = haversine_km(
    segments["shape_pt_lat"].values, segments["shape_pt_lon"].values,
    segments["next_lat"].values, segments["next_lon"].values
)
shape_km = segments.groupby("shape_id", as_index=False)["seg_km"].sum().rename(columns={"seg_km": "shape_km"})
shape_km["shape_id"] = shape_km["shape_id"].astype(str)

# Coordinate distance fallback calculation using stop_times coordinates
st = stop_times.copy()
st["trip_id"] = st["trip_id"].astype(str)
st["stop_sequence"] = pd.to_numeric(st["stop_sequence"], errors="coerce")
st2 = st.merge(stops[["stop_id", "stop_lat", "stop_lon"]], on="stop_id", how="left")
st2 = st2.sort_values(["trip_id", "stop_sequence"])
st2["next_lat"] = st2.groupby("trip_id")["stop_lat"].shift(-1)
st2["next_lon"] = st2.groupby("trip_id")["stop_lon"].shift(-1)
seg = st2.dropna(subset=["stop_lat", "stop_lon", "next_lat", "next_lon"]).copy()
seg["seg_km"] = haversine_km(
    seg["stop_lat"].values, seg["stop_lon"].values,
    seg["next_lat"].values, seg["next_lon"].values
)
trip_distance_fallback = seg.groupby("trip_id", as_index=False)["seg_km"].sum().rename(columns={"seg_km": "trip_km"})
trip_distance_fallback["trip_id"] = trip_distance_fallback["trip_id"].astype(str)

# Resolve distances by mapping physical shapes, using coordinate fallbacks if needed
active_bvg_trips["shape_id"] = active_bvg_trips["shape_id"].astype(str)
daily = active_bvg_trips.merge(shape_km, on="shape_id", how="left")
daily = daily.merge(trip_distance_fallback, on="trip_id", how="left")
daily["trip_km"] = daily["shape_km"].fillna(daily["trip_km"]).fillna(0)

# ------------------------------------------------------------------------------
# 2.5) Adjust for scheduled frequency datasets (if present)
# ------------------------------------------------------------------------------
if 'frequencies' in globals() and frequencies is not None and len(frequencies) > 0:
    freq = frequencies.copy()
    freq["trip_id"] = freq["trip_id"].astype(str)

    def get_secs(t_str):
        parts = t_str.split(":")
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])

    freq["start_secs"] = freq["start_time"].apply(get_secs)
    freq["end_secs"] = freq["end_time"].apply(get_secs)
    freq["n_departures"] = ((freq["end_secs" ] - freq["start_secs"]) / freq["headway_secs"]).apply(np.floor) + 1
    freq_counts = freq.groupby("trip_id", as_index=False)["n_departures"].sum()
    daily = daily.merge(freq_counts, on="trip_id", how="left")
    daily["n_departures"] = daily["n_departures"].fillna(1)
else:
    daily["n_departures"] = 1

# Aggregate all scheduled running distances to define total daily kilometers
daily["trip_km_total"] = daily["trip_km"] * daily["n_departures"]
zfd_daily_bus_km = daily["trip_km_total"].sum()

print("\nRESULTS")
print("n_bus_lines =", int(n_bus_lines))
print("daily_bus_km =", round(float(zfd_daily_bus_km), 2))

display(
    daily[[line_col, "route_id", "trip_id", "shape_id", "trip_km", "n_departures", "trip_km_total"]]
    .drop_duplicates()
    .head(10)
)

# ------------------------------------------------------------------------------
# 2.6) Create Berlin City Row metrics mapping for the combined summary output
# ------------------------------------------------------------------------------
zfd_daily_bus_km = zfd_daily_bus_km
zfd_energy_full_bev_mwh_day = float(daily_bus_km * 1.30 / 1000) #Battery energy, before charging losses. The same 1.30 kWh/km factor applies to all cities
zfd_n_bus_lines = n_bus_lines
zfd_fleet_total = 1500
zfd_ze_fleet = 280
zfd_ze_share_pct = zfd_ze_fleet / zfd_fleet_total * 100
zfd_fleet_data_year = 2025
zfd_ze_target_year = 2030
zfd_charging_model = "mixed"
zfd_grid_co2_g_kwh = float(337) #Midpoint of the range given of the average national electricity generation CO2 factor for 2025 (or latest complete year available) sourced from https://carbonrecycling.co.uk/emission-factors/electricity/germany

zfd_row = {
    'city': zfd_city,
    'operator': zfd_operator,
    'reference_date': zfd_reference_date,
    'n_bus_lines': zfd_n_bus_lines,
    'daily_bus_km': zfd_daily_bus_km,
    'fleet_total': zfd_fleet_total,
    'ze_fleet': zfd_ze_fleet,
    'ze_share_pct': zfd_ze_share_pct,
    'fleet_data_year': zfd_fleet_data_year,
    'ze_target_year': zfd_ze_target_year,
    'charging_model': zfd_charging_model,
    'energy_full_bev_mwh_day': zfd_energy_full_bev_mwh_day,
    'grid_co2_g_kwh' : zfd_grid_co2_g_kwh,
    'source_urls': '; '.join(zfd_source_urls),
}

zfd_file_1 = pd.DataFrame([zfd_row])
display(zfd_file_1)
print('\nCurrent Berlin row saved in memory.')

#From file 1, we can now fill in the final row needed, which is Madrid. All these values and answers for the Madrid row are taken from files 1 and 2.
m_city = "Madrid"
m_operator = "EMT Madrid"
m_reference_date ="2026-11-18"
m_n_bus_lines = 234
m_daily_bus_km = float(338950)
m_fleet_total = 2210
m_ze_fleet = 440
m_ze_share_pct = m_ze_fleet / m_fleet_total * 100
m_fleet_data_year = 2025
m_ze_target_year = 2030
m_charging_model = "mixed"
m_energy_full_bev_mwh_day = 444.4000000
m_grid_co2_g_kwh = float(108.4)

madrid_row = {
    'city': m_city,
    'operator': m_operator,
    'reference_date': m_reference_date,
    'n_bus_lines': m_n_bus_lines,
    'daily_bus_km': m_daily_bus_km,
    'fleet_total': m_fleet_total,
    'ze_fleet': m_ze_fleet,
    'ze_share_pct': m_ze_share_pct,
    'fleet_data_year': m_fleet_data_year,
    'ze_target_year': m_ze_target_year,
    'charging_model': m_charging_model,
    'energy_full_bev_mwh_day': m_energy_full_bev_mwh_day,
    'grid_co2_g_kwh' : m_grid_co2_g_kwh,
    'source_urls': "nan"
}
madrid_file = pd.DataFrame([madrid_row])
display(madrid_file)
print('\nCurrent Madrid row saved in memory.')



#combined_file_1 = pd.concat([madrid_row,brussels_row,helsinki_row, zfd_file_1], ignore_index=True)
combined_file_1 = pd.concat([pd.DataFrame([madrid_row]), brussels_row, helsinki_row, zfd_file_1], ignore_index=True)
drive_output_path = '/content/drive/MyDrive/Datathlon/Objective_2/File_1_Brussels_Helsinki_Berlin.csv'
combined_file_1.to_csv(drive_output_path, index=False)

print(combined_file_1)
print(combined_file_1.shape)

# Define the path in your Google Drive
drive_output_path = '/content/drive/MyDrive/Datathlon/Objective_2/File_1_Madrid_Brussels_Helsinki_Berlin.csv'

# Alternatively, if you want it in the root folder of your Google Drive, use:
# drive_output_path = '/content/drive/MyDrive/File_1_Helsinki(1).csv'

# Export the DataFrame
helsinki_row.to_csv(drive_output_path, index=False)
print('Successfully saved to Google Drive:', drive_output_path)

"""
ZE Bus Benchmark – Two visualisations from 'File_1_Madrid_Brussels_Helsinki_Berlin.csv'
  Left:  Graph 13 – Energy Intensity (kWh per bus-km)
  Right: Graph 9  – CO₂ per bus-km dot plot (modified, with fleet-size bubbles)

Requirements: pandas, matplotlib, numpy
"""

import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

# ── 1. Load data ─────────────────────────────────────────────────────────────
FILE = "/content/drive/MyDrive/Datathlon/Deliverables/Deliverable 2/File_1_Madrid_Brussels_Helsinki_Berlin.csv"              # ← adjust path if needed



df = pd.read_csv(FILE)

# Standardise column names: strip whitespace, lowercase, underscores
df.columns = (df.columns
               .str.strip()
               .str.lower()
               .str.replace(r"[  ]+", "_", regex=True))

# Map common header variants to the names the script expects
RENAME = {
    "energy_full_bev_mwh_day": "energy_full_bev_mwh_day",
    "energy_full_bev_mwh/day": "energy_full_bev_mwh_day",
    "daily_bus_km":            "daily_bus_km",
    "grid_co2_g_kwh":          "grid_co2_g_kwh",
    "grid_co2_g/kwh":          "grid_co2_g_kwh",
    "fleet_total":             "fleet_total",
}
df.rename(columns={k: v for k, v in RENAME.items() if k in df.columns},
          inplace=True)

# ── 2. Calculated columns ───────────────────────────────────────────────────
df["kwh_per_km"]     = (df["energy_full_bev_mwh_day"] * 1_000) / df["daily_bus_km"]
df["co2_per_buskm"]  = df["kwh_per_km"] * df["grid_co2_g_kwh"]

# ── 3. Colour palette (matches your Tableau theme) ──────────────────────────
CITY_COLORS = {
    "Helsinki": "#E8777D",   # pink / coral
    "Madrid":   "#6EC8C8",   # teal
    "Brussels": "#F5A623",   # orange
    "Berlin":   "#8B9DC3",   # grey-blue
}
BG_COLOR   = "#2B2D42"      # dark background
TEXT_COLOR = "#EAEAEA"       # light text
GRID_COLOR = "#444466"       # subtle grid lines

# ── 4. Build figure ─────────────────────────────────────────────────────────
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(16, 7),
                                gridspec_kw={"width_ratios": [1, 1.4]})
fig.patch.set_facecolor(BG_COLOR)
for ax in (ax1, ax2):
    ax.set_facecolor(BG_COLOR)
    ax.tick_params(colors=TEXT_COLOR, labelsize=11)
    for spine in ax.spines.values():
        spine.set_visible(False)

# ═══════════════════════════════════════════════════════════════════════════
# LEFT — Graph 13: Energy Intensity bar chart
# ═══════════════════════════════════════════════════════════════════════════
cities = df["city"].tolist()
kwh    = df["kwh_per_km"].tolist()
colors = [CITY_COLORS[c] for c in cities]

bars = ax1.bar(cities, kwh, color=colors, width=0.55,
               edgecolor="white", linewidth=0.6)

for bar, val in zip(bars, kwh):
    ax1.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.01,
             f"{val:.2f}", ha="center", va="bottom",
             fontsize=12, fontweight="bold", color=TEXT_COLOR)

ax1.set_ylabel("kWh per bus-km", fontsize=13, color=TEXT_COLOR, labelpad=10)
ax1.set_title("Graph 13 – Energy Intensity per Bus-Km",
              fontsize=14, fontweight="bold", color=TEXT_COLOR, pad=14)
ax1.set_ylim(0, max(kwh) * 1.18)
ax1.yaxis.grid(True, color=GRID_COLOR, linewidth=0.5, alpha=0.6)
ax1.set_axisbelow(True)

# ═══════════════════════════════════════════════════════════════════════════
# RIGHT — Graph 9: CO₂ per bus-km bubble plot
# ═══════════════════════════════════════════════════════════════════════════
co2_vals   = df["co2_per_buskm"].values
fleet_vals = df["fleet_total"].values

max_area = 2800
areas    = (fleet_vals / fleet_vals.max()) * max_area
y_pos    = np.full(len(df), 0.5)

for i, city in enumerate(cities):
    ax2.scatter(co2_vals[i], y_pos[i],
                s=areas[i], color=CITY_COLORS[city],
                edgecolors="white", linewidths=1.2, zorder=3)
    ax2.text(co2_vals[i], 0.32, city,
             ha="center", va="top", fontsize=11,
             fontweight="bold", color=CITY_COLORS[city])

# Average reference line
avg = co2_vals.mean()
ax2.axvline(avg, color="white", linewidth=1.2, linestyle="--", zorder=2)
ax2.text(avg + 8, 0.82, "Average", fontsize=11, color="white", va="top")

ax2.set_xlabel("CO₂ per bus-km (g)", fontsize=13, color=TEXT_COLOR, labelpad=10)
ax2.set_title("Graph 9 – CO₂ Intensity Dot Plot (Full BEV)",
              fontsize=14, fontweight="bold", color=TEXT_COLOR, pad=14)
ax2.set_xlim(-30, max(co2_vals) * 1.15)
ax2.set_ylim(0, 1)
ax2.yaxis.set_visible(False)
ax2.xaxis.grid(True, color=GRID_COLOR, linewidth=0.5, alpha=0.6)
ax2.set_axisbelow(True)

# Fleet-size legend
ref_sizes = [1000, 1500, 2200]
ref_areas = [(s / fleet_vals.max()) * max_area for s in ref_sizes]
legend_els = [Line2D([0], [0], marker='o', color='none',
                     markerfacecolor='grey', markersize=np.sqrt(a) / 1.8,
                     markeredgecolor='white', markeredgewidth=0.6,
                     label=f"{s:,} buses")
              for s, a in zip(ref_sizes, ref_areas)]
ax2.legend(handles=legend_els, loc="upper right",
           fontsize=10, frameon=False, labelcolor=TEXT_COLOR,
           title="Fleet Total", title_fontsize=11)
ax2.get_legend().get_title().set_color(TEXT_COLOR)

# ── 5. Save / show ──────────────────────────────────────────────────────────
plt.tight_layout(pad=3)
plt.savefig("ze_benchmark_graphs.png", dpi=200, facecolor=BG_COLOR,
            bbox_inches="tight")
plt.show()
print("✓ Saved → ze_benchmark_graphs.png")
