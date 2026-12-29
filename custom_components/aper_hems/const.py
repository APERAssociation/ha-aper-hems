DOMAIN = "aper_hems"

CONF_PRODUCTION_ENTITY = "production_entity"
CONF_GRID_ENTITY = "grid_entity"
CONF_BATTERY_ENTITY = "battery_entity"
CONF_UPDATE_INTERVAL = "update_interval"
CONF_API_KEY = "api_key"
CONF_BATTERY_SOC_ENTITY = "battery_soc_entity"
CONF_GRID_IMPORT_POSITIVE = "grid_import_positive"
CONF_METER_PRODUCTION = "meter_production"
CONF_METER_IMPORT = "meter_import"
CONF_METER_EXPORT = "meter_export"
CONF_METER_BATTERY_CHARGE = "meter_battery_charge"
CONF_METER_BATTERY_DISCHARGE = "meter_battery_discharge"
CONF_BATTERY_CHARGE_POSITIVE = "battery_charge_positive"
CONF_CONSUMERS = "consumers"
CONF_SUBTRACT_ENTITIES = "subtract_entities"
# Entities added to a consumer (a group: power sensors or energy counters, mixed freely with the main one)
CONF_ADD_ENTITIES = "add_entities"
# A car plugged in: the planning asked again this long after, once the site knows it (the devices are sent within 10 s)
PLUG_PLANNING_SECONDS = 12
CONF_CONSUMER_POWER_ENTITY = "consumer_power_entity"

# Solar production forecast: the solar fields (one per roof side), each with the sensors of Open-Meteo Solar Forecast (or
# Forecast.Solar) for today and tomorrow, whose "watts" attribute gives the power expected at each time; all of them are added
# up and sent with the measurements of each quarter of an hour
CONF_SOLAR_FIELDS = "solar_fields"
CONF_FORECAST_TODAY_ENTITY = "today_entity"
CONF_FORECAST_TOMORROW_ENTITY = "tomorrow_entity"
# The first version: a plain list of sensors, still read
CONF_SOLAR_FORECAST = "solar_forecast_entities"
SOLAR_FORECAST_ATTRIBUTE = "watts"
# How long the forecasts read are kept, for the quarters sent later (the night, the backfill of the last hours)
SOLAR_FORECAST_KEEP_HOURS = 72
# Points further apart are not interpolated
SOLAR_FORECAST_MAX_GAP_MINUTES = 120

# Charging stations and cars, kept in the options for the piloting to come
CONF_CHARGERS = "chargers"
CONF_CARS = "cars"
CONF_NAME = "name"
CONF_CHARGER_SWITCH_ENTITY = "switch_entity"
CONF_CHARGER_CURRENT_ENTITY = "current_entity"
# The status of the station (charging, plugged in, ready…), or just "cable plugged in": the site reads its words.
# Its key keeps its first name, so that the stations already configured keep it
CONF_CHARGER_PLUGGED_ENTITY = "plugged_entity"
CONF_CHARGER_POWER_ENTITY = "power_entity"
CONF_CHARGER_ENERGY_ENTITY = "energy_entity"
# The range the station can be controlled in: its phases (switchable between mono and tri, mono or tri) and its current
CONF_CHARGER_PHASES = "phases"
# Its brand: the site reads its statuses with the words of the brand, and the control will use its own way
CONF_CHARGER_BRAND = "brand"
CHARGER_BRANDS = {
    "wallbox": "Wallbox",
    "easee": "Easee",
    "tesla": "Tesla Wall Connector",
    "zaptec": "Zaptec",
    "goe": "go-e Charger",
    "keba": "KEBA",
    "other": "Autre",
}
CONF_CHARGER_MIN_CURRENT = "min_current"
CONF_CHARGER_MAX_CURRENT = "max_current"
PHASES_SWITCHABLE = "mono_tri"
PHASES_MONO = "mono"
PHASES_TRI = "tri"
DEFAULT_MIN_CURRENT = 6
DEFAULT_MAX_CURRENT = 16
CONF_CAR_BRAND = "brand"
CONF_CAR_SOC_ENTITY = "soc_entity"
CONF_CAR_STATUS_ENTITY = "status_entity"
CONF_CAR_CAPACITY = "capacity_kwh"

# The highest power the home can take from the grid (kW: its subscription, its main breaker): the HEMS never plans a charge
# above it
CONF_GRID_MAX_KW = "grid_max_kw"
# The entity id typed for the planning before 1.27 (a real sensor since: sensor.py): read once, to give the same id to it
FORMER_PLANNING_ENTITY = "planning_entity"
PLATFORMS = ["sensor"]
# Sent only when the member ticks it: the energy integrations installed, and the address in the home of the devices of the page "Mes
# appareils" of the Cockpit (installed.py, network.py)
CONF_SHARE_DEVICES = "share_devices"
DEVICES_SHARE_DEFAULTS = {
    CONF_SHARE_DEVICES: False,
}
# Control of the battery: the mode entity (input_select or select) set at each quarter of an hour from the planning, the option
# for each source of the planning, and the test mode (nothing is set, what would be is written into the commands sensor)
CONF_CONTROL_MODE_ENTITY = "control_mode_entity"
CONF_CONTROL_CHARGE_GRID = "control_charge_grid"
CONF_CONTROL_GRID_ONLY = "control_grid_only"
CONF_CONTROL_AUTO = "control_auto"
CONF_CONTROL_TEST = "control_test"
CONTROL_DEFAULTS = {
    CONF_CONTROL_CHARGE_GRID: "Chargement Tarifs Dynamiques",
    CONF_CONTROL_GRID_ONLY: "Mode Charge Solaire Seule",
    CONF_CONTROL_AUTO: "Mode Autoconsommation",
    CONF_CONTROL_TEST: True,
}
# The action of the quarter of an hour in progress with the words of the Pilote project (sensor.action_energie_actuelle), shown
# by the "action" sensor, so that the automations made for it work as they are
PILOTE_ACTIONS = {
    "charge_grid": "Charging",
    "grid_only": "Consommation sur le Grid",
    "solar": "Discharging",
    "discharge": "Discharging",
}
# A planning older than this is not followed any more: the battery goes back to self-consumption
CONTROL_MAX_PLANNING_AGE_MINUTES = 30

# Control of the charging stations (drivers/): the station the planning charges the car on is started when the planning says
# "charge" and stopped otherwise (a charge the settings do not want is stopped again every minute), its current set every
# minute: in "Solaire d'abord" on the solar surplus (down to its lowest current), at its highest otherwise or without sun.
# Test mode: nothing is sent, what would be is written into the commands sensor of the stations
CONF_CHARGERS_CONTROL = "chargers_control"
CONF_CHARGERS_CONTROL_TEST = "chargers_control_test"
# A notification in Home Assistant for each start, stop, phases, refusal or block of a station (not its current, every minute)
CONF_CHARGERS_NOTIFY = "chargers_notify"
CHARGERS_CONTROL_DEFAULTS = {
    CONF_CHARGERS_CONTROL: False,
    CONF_CHARGERS_CONTROL_TEST: True,
    CONF_CHARGERS_NOTIFY: True,
}
# "Solaire d'abord" or "Bon tarif et soleil", plugged in, no grid charge planned: a surplus seen live (export, battery charge)
# reaching the lowest current this long starts a charge, its current following the surplus each minute, stopped once it has
# been under the lowest current this long (no stopping at each cloud)
SUN_START_MINUTES = 3
SUN_STOP_MINUTES = 5
# A charge on the sun never started again sooner after the last stop: a station and a car are not switched on and off
SUN_RESTART_MINUTES = 15
# A charge the station starts by itself this long after the car is plugged in, while the planning wants none, is stopped (later
# on, a charge started by hand from its app holds)
PLUG_START_WINDOW_MINUTES = 10
# A charge going on that the settings do not want (started by the station, the car, its app or by hand; a stop not followed): stopped
# at the next minute, and again every minute while it goes on (a car that starts charging once plugged in is stopped at once;
# members do not see a charge going on that they did not want)
UNWANTED_STOP_MINUTES = 1
# Home Assistant just started: a charge going on is left as it is this long (its sensors, the production, the current of the
# station, are not all there yet: a charge on the sun looked unwanted and was stopped, then held 15 minutes)
STARTUP_GRACE_MINUTES = 5
UNWANTED_REPEAT_MINUTES = 1
# A station that switches, on such a surplus: three phases once it reaches the lowest three-phase current with this margin, one
# when it falls under it by this margin; up to three held SUN_STOP_MINUTES first (each change pauses and starts the charge again),
# down to one after SUN_PHASE_DOWN_MINUTES (three phases at their lowest current buy from the grid meanwhile)
SUN_PHASE_MARGIN_W = 300
SUN_PHASE_DOWN_MINUTES = 1
# Back up to three phases never sooner than this after going down to one: a sun hesitating around the three-phase threshold
# (passing clouds) does not pause the charge every few minutes; three phases at most every SUN_PHASE_UP_HOLD_MINUTES
SUN_PHASE_UP_HOLD_MINUTES = 15
# "Solaire d'abord" with the house's base load sent by the site (the car under its level wanted): a charge starts once the sun
# makes more than the base load for SUN_START_MINUTES and keeps at least its lowest current while it does (none of the sun
# exported, what it does not give is bought), stopped once under it for SUN_STOP_MINUTES. Meanwhile the battery of the house gives
# the difference only once it is ahead of the planning by SUN_BATTERY_START_KWH, until it is ahead by SUN_BATTERY_STOP_KWH only
# (no going back and forth); otherwise it keeps its energy ("Consommer sur le grid")
SUN_BATTERY_START_KWH = 7
SUN_BATTERY_STOP_KWH = 5
# A car that wants no energy this long (SuspendedEV) is full or follows its own schedule: nothing more until it is
# unplugged. Shorter, it is only waking up after a start
DONE_AFTER_MINUTES = 5
# A start the station did not follow (the command went through, the charge did not start: its connection to Home Assistant
# coming back, a remote start rejected): tried again after this long, this many times at most, then nothing until unplugged
START_CHECK_MINUTES = 2
START_TRIES = 5
# The connection's limit (grid_max_kw): a charge is lowered as soon as the import goes above it (looked at, at most, every
# few seconds), and raised again only when this margin is left under it (no going up and down)
GRID_PROTECT_SECONDS = 5
GRID_RAISE_MARGIN_W = 300
# After a cut, what the house took then is kept in mind this long (a heat pump or a boiler coming back every 20 minutes): the car is not
# raised above what would have fitted. Coming back this close to it, it counts again
GRID_HOLD_MINUTES = 30
GRID_HOLD_NEAR_W = 500
# What the car takes follows a new current with a delay: the house is not measured before
GRID_SETTLED_SECONDS = 60
# A charge on the grid starts at the lowest current, then goes up by this much each minute at most (6 → 10 → 14 → 16 A): the
# grid shows what the car really takes before more is asked, never a jump of 11 kW on a house already loaded
RAMP_STEP_A = 4
# The voltage of a phase, to turn the solar surplus into amperes: 400 V between phases, 400 / √3 ≈ 230.9 V to the neutral
# (a three-phase station takes √3 × 400 V = 692.8 W per ampere)
PHASE_VOLTS = 400 / 3 ** 0.5

# The solar batteries of the home: their name, capacity and level (%), sent to the site with the cars (the simulator starts
# from them)
CONF_BATTERIES = "batteries"
CONF_BATTERY_CAPACITY = "capacity_kwh"
CONF_BATTERY_LEVEL_ENTITY = "soc_entity"
# How the HEMS may use it: its lowest and highest level (%), what it gives back of what it takes (%), what a kWh through it
# costs in wear (ct) and the level wanted at the end of the day (%), for the next night until the prices of the next day
CONF_BATTERY_MIN_SOC = "min_soc"
CONF_BATTERY_MAX_SOC = "max_soc"
CONF_BATTERY_EFFICIENCY = "efficiency"
CONF_BATTERY_WEAR = "wear_ct"
CONF_BATTERY_END_SOC = "end_soc"
# The highest power it charges and gives at (kW)
CONF_BATTERY_CHARGE_KW = "charge_kw"
CONF_BATTERY_DISCHARGE_KW = "discharge_kw"
BATTERY_DEFAULTS = {
    CONF_BATTERY_CHARGE_KW: 5,
    CONF_BATTERY_DISCHARGE_KW: 5,
    CONF_BATTERY_MIN_SOC: 10,
    CONF_BATTERY_MAX_SOC: 100,
    CONF_BATTERY_EFFICIENCY: 90,
    CONF_BATTERY_WEAR: 3,
    CONF_BATTERY_END_SOC: 30,
}

DEFAULT_UPDATE_INTERVAL = 15

# APER site: the key is sent in the "Authorization: Bearer <key>" header
API_BASE_URL = "https://aper-association.ch"
API_URL = f"{API_BASE_URL}/api/energydata"
COVERAGE_API_URL = f"{API_BASE_URL}/api/energydata/coverage"
# Cars and charging stations with the state of their entities, for the cockpit's "Véhicule électrique" page: sent at each
# change (every 10 s at most) and every 5 minutes anyway
DEVICES_API_URL = f"{API_BASE_URL}/api/energydata/devices"
DEVICES_MIN_SECONDS = 10
DEVICES_HEARTBEAT_SECONDS = 300
# The planning of the HEMS by quarter of an hour (today and tomorrow), fetched at the start of each quarter of an hour with the
# values of that moment (the best plan for the real conditions: the level of the battery, the sun and the house then)
PLANNING_API_URL = f"{API_BASE_URL}/api/energydata/planning?days=2"
# The mode and the highest grid price of the charge, changed from the buttons of the alert of a car plugged in
CHARGE_SETTINGS_API_URL = f"{API_BASE_URL}/api/energydata/chargesettings"
# What each mode would give the car plugged in by its next departure, and the departure chosen from the alert ("Auto")
CHARGE_OPTIONS_API_URL = f"{API_BASE_URL}/api/energydata/charge-options"
DEPARTURE_API_URL = f"{API_BASE_URL}/api/energydata/departure"
# The car the member says is plugged into a station, from the alert of a station without car (its status never said so)
PLUGGED_CAR_API_URL = f"{API_BASE_URL}/api/energydata/plugged-car"
# The configuration the APER proposes, waiting for the member to accept it or not, and their answer (/{id})
# The panels drawn in the Cockpit ("Mes panneaux"), and how often Open-Meteo is asked the sun they will receive (sunforecast.py)
PANELS_API_URL = f"{API_BASE_URL}/api/energydata/panels"
PRODUCTION_API_URL = f"{API_BASE_URL}/api/energydata/production"
PANELS_FORECAST_MINUTES = 30
# What the panels really gave is learned from once a day (sunforecast.learn), sooner when it could not be read
PANELS_LEARN_MINUTES, PANELS_LEARN_AGAIN_MINUTES = 1440, 60
PANELS_CHECK_MINUTES = 5
PANELS_READ_MINUTES = 360
PROPOSAL_API_URL = f"{API_BASE_URL}/api/energydata/proposal"
# Asked again this often (the live connection says at once that there is one)
PROPOSAL_CHECK_MINUTES = 15
# The notifications of the APER (news.py): read when the site says so, at start and every hour
NEWS_API_URL = f"{API_BASE_URL}/api/energydata/announcements"
NEWS_CHECK_MINUTES = 60
COCKPIT_NEWS_URL = f"{API_BASE_URL}/cockpit/#news"
# A touch on an alert of the charge: the page of the charge, made for a phone (all the choices on one screen)
COCKPIT_CARS_URL = f"{API_BASE_URL}/cockpit/recharge.html"
# The log of the HEMS: what the plugin commanded (stations, battery), why, and the figures of that moment, sent every minute
# (kept 5 days on the site, for the admins); at most this many waiting when the site does not answer
LOGS_API_URL = f"{API_BASE_URL}/api/energydata/logs"
LOGS_MAX_WAITING = 500
# Live values for the cockpit: a WebSocket kept open to the site, which says when a cockpit is watching
# ("watch" message). Values are then sent at each change (at most once a second) and every 10 s anyway.
LIVE_WS_URL = "wss://aper-association.ch/api/energydata/live"
LIVE_HEARTBEAT_SECONDS = 10
LIVE_RECONNECT_MIN_SECONDS = 5
LIVE_RECONNECT_MAX_SECONDS = 300

# Quarters of an hour exchanged with the server: UTC, "2026-10-06T10:15:00Z"
SLOT_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
CONSUMER_NAME_LENGTH = 100

# Weather of each quarter of an hour, fetched from Home Assistant so that each home has its own Open-Meteo quota.
# Free for non-commercial use, data under CC BY 4.0 (Open-Meteo.com).
WEATHER_API_URL = "https://api.open-meteo.com/v1/forecast"
WEATHER_VARIABLES = (
    "temperature_2m,apparent_temperature,wind_speed_10m,uv_index,relative_humidity_2m,"
    "surface_pressure,precipitation,cloud_cover,weather_code"
)
# The forecast API keeps about three months of past data
WEATHER_MAX_PAST_DAYS = 90

BACKFILL_DAYS = 45
BACKFILL_MAX_RETRIES = 2
BACKFILL_INTERVAL_HOURS = 6
