# Battery Manager Home Assistant Integration

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![CI](https://github.com/danielr0815/battery-manager-ha/actions/workflows/validate.yml/badge.svg)](https://github.com/danielr0815/battery-manager-ha/actions/workflows/validate.yml)
[![License: MIT](https://img.shields.io/github/license/danielr0815/battery-manager-ha.svg)](LICENSE)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.8.0+-blue.svg)](https://www.home-assistant.io/)

Simulation-based battery energy optimization for AC-coupled PV systems without
feed-in remuneration: the integration plans hourly energy flows over the full
forecast horizon and derives switching recommendations from a lexicographic
objective hierarchy — surplus loads **never** cause grid import, the battery
SOC is kept **as high as possible**, and remaining surplus is absorbed **as
late as possible**, just early enough to prevent export.

An optional [one-shot grid charge](docs/F-GRID-CHARGE.md) lets an operator
request a target state of charge for an individual battery, immediately or
within a price-aware window. Both grid orders and control of the Victron
charge interlock are disabled by default.

After setup, open **Battery Manager** in the Home Assistant sidebar.
The [sidebar page](#battery-manager-in-the-sidebar) and [dashboard cards](#dashboard-cards-bundled)
ship with the integration. **Upgrading to 0.87.0?** Existing cards now open
in compact view. Choose **Card view → Full** to keep the detailed dashboard.

New to the code base? Start with **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**
— the code map, the update cycle, and the glossary of the shorthand used in the
comments and design docs.

## How it works

Modelled topology (PV is AC-coupled; the battery charges through an AC→DC
charger and discharges through a DC→AC inverter; DC loads hang off the
battery):

```
PV ────────────────┐
                   ├── AC loads (house)          Grid
Grid ──────────────┤
                   │
             Charger (AC→DC)              Inverter (DC→AC, switchable)
                   │                               │
                   └────────── Battery ────────────┘
                                  │
                            DC loads (24 V rail)
```

Every ~5 minutes (and on input changes, debounced) the planner runs:

1. **Battery policy** — active reserve mode preserves DC battery energy through
   available power supplies when discharge creates no needed solar headroom.
   PV covers house loads and actual PSU intake at the same grid connection;
   sufficient PV releases automatic support even at full SOC. The entire
   available forecast horizon determines preparation. Existing DC discharge
   can move into expensive periods between solar recharges, without increasing
   its budget or AC permissions. Manual requests and protection take priority.
   With reserve mode off, **threshold search** applies: for every candidate SOC
   threshold the full horizon
   is simulated with the *actual* policy `inverter on ⇔ SOC > threshold`; the
   candidate with the lowest cost (grid import − terminal battery value +
   small export penalty) wins. "Make room before a sunny day, hold reserve
   before a cloudy one" emerges from the cost function on its own.
2. **Surplus allocation** — hours in which energy would be exported are
   assigned to configured surplus loads (powerstations, dehumidifier, …),
   in parallel when the surplus suffices, by priority when it does not.
   Every assignment is re-simulated over the *whole* horizon: a surplus load
   may never cause additional grid import and never violate the SOC buffer.
3. **Appliance handling** — a detected washer/dishwasher run adds its
   remaining consumption to the forecast; an optional advisor entity signals
   when a full run could start right now without any grid import.
4. **Emergency support** — if the battery would still fall through its
   minimum, the integration itself switches the configured grid PSUs
   (24 V DC/DC replacement, 48 V support PSU) as last-resort protection.

## Entities

| Entity | Meaning |
|---|---|
| `binary_sensor.…_inverter_recommendation` | Recommended state for the real discharge inverter (hysteresis + minimum switch interval applied) |
| `sensor.…_soc_threshold` | Legacy threshold-search result (%); not the control target in active reserve mode |
| `sensor.…_min/max_soc_forecast` | SOC range over the horizon |
| `sensor.…_hours_to_max_soc` | Hours until the maximum SOC is reached |
| `sensor.…_grid_import_forecast` | Expected grid import over the **whole planning horizon** (kWh, not just today; per-day split in the `daily` / `today_kwh` / `tomorrow_kwh` attributes) |
| `sensor.…_lost_surplus` | Surplus that will still be exported/wasted over the **whole planning horizon** (kWh) — a horizon sum, **not** a "today" figure. E.g. `7.9 kWh` at 05:00 covers all forecast days, while that single day realised `0.58 kWh`. The per-day breakdown is in the `daily` attribute (and `today_kwh` / `tomorrow_kwh`), mirrored on the `soc_forecast` sensor's `daily` attribute. |
| `sensor.…_soc_forecast` | Planned SOC curve (state: SOC in one hour; attributes: full plan for the bundled dashboard card) |
| `binary_sensor.<load>_recommendation` | Per surplus load: switch it on now (attributes: planned hours/energy) |
| `binary_sensor.<appliance>_start_window` | Per appliance: a full run fits into the surplus right now |
| `binary_sensor.…_24v/48v_grid_support` | State of the emergency support paths (switched directly by the integration) |

The [SOC forecast](docs/F-SOC-OUTLOOK.md) uses measured battery discharge
and AC input as its primary projection while comparable supply is expected.
It can cover the entire plan, even beyond 24 hours. Confidence decreases
with lead time. The card displays one SOC line and uses the sensor forecast
when the conditional estimate is unavailable. Low grid import preserves
observation time. Crediting 48 V support then requires measured zero PV,
verified darkness or comparable PV-free operation within the last 72 hours.
The compact `outlook_status` attribute records the active basis and the
last interruption. Switching decisions always use the safety plan. The forecast
entity exposes the projected SOC in `forecast`, the comparison in `safety_soc`
on each point, supply details in `soc_outlook` and paired errors in
`outlook_validation`. When the measurements lapse, the displayed forecast
reverts to the safety plan until a new qualified forecast is available.
The one-hour state is interpolated between published plan points. A shorter
plan uses its final point. Time to maximum is expressed in elapsed hours.

## Optional vacation detection

Open **Battery Manager → Configure** and select a door contact and at least
one high or normal presence sensor. Start in **Observe** to check the
decisions on the full consumption card. Switch to **Automatic** to let a new
departure operate the vacation switch. Detection defaults to off.

- High sensitivity reacts immediately. Normal filters isolated signals up
  to three minutes. Low requires ten minutes or corroborating presence.
  Use supporting sensors for pet rooms. They never decide on their own.
- The defaults are 15 minutes of quiet after a door cycle, 12 hours away
  before vacation and a 30-minute allowance for visitors. A second door
  cycle followed by quiet confirms that the visitor left.
- Manual ON stays on until manually cleared. Manual OFF blocks automatic
  activation for the current absence. Disabling detection leaves an
  active vacation switch under manual control.

To mark a missed vacation, run **Battery Manager → Correct vacation history**
with the entry and the actual start and end times inside the learning window.
This adds historical evidence without switching devices. Overlapping times
count once. Check the dates carefully as the action only adds evidence.
See the [detection and learning contract](docs/F-PRESENCE.md).

## Installation

### HACS (custom repository)

1. HACS → Integrations → ⋮ → *Custom repositories* →
   `https://github.com/danielr0815/battery-manager-ha` (category *Integration*)
2. Download **Battery Manager**, restart Home Assistant.
3. Settings → Devices & Services → *Add Integration* → **Battery Manager**.

### Manual

Copy `custom_components/battery_manager/` into your `config/custom_components/`
directory and restart Home Assistant.

## Configuration

The base config flow asks for:

- **Input entities**: battery SOC sensor (%), three daily PV forecast sensors
  (kWh: today / tomorrow / day after tomorrow, e.g. from Solcast or
  Forecast.Solar).
- **System parameters**: battery (capacity, SOC limits, efficiencies), PV
  hourly distribution, AC/DC base load profiles, charger/inverter limits.
- **Planner tuning**: SOC safety buffer (dynamic: computed from the learned
  consumption-profile quantiles and clamped to 3–15 %; fixed fallback 5 %),
  hysteresis (±1 %), threshold inertia (2 %), minimum switch interval (60 s).
- **Emergency support** (optional): switch entities for the 48 V support PSU
  (fixed power, default 60 W) and the 24 V PSU replacing the DC/DC converter.

**Surplus loads**, **storage cascades** and **appliances** are added as sub-entries on the
integration card (*Add surplus load* / *Add appliance*):

- Surplus load: nominal power, allowed battery share (default 15 %),
  energy-limited flag with capacity + target SOC (powerstations), optional
  SOC / power-feedback / availability entities. Priority is **configurable
  per load** (since v0.8.2; new loads append at the end); loads run in
  parallel when the surplus suffices.
- Appliance: detection entity (power sensor or state), energy + duration per
  run, optional start-window advisor entity.
- Storage cascade: ordered Root→Leaf storage loads followed by one continuous
  terminal load. New cascades start with automation **off**. See the
  [specification](docs/F-CASCADE-STORAGE.md) and
  [design](docs/CASCADE-STORAGE-DESIGN.md).

For loads with a configured control switch the integration switches the
charging path **itself** (input plug + charge-enable gate, see
[Charging-path control](#charging-path-control-powerstations)); without one
it emits recommendation entities for your own automations. The emergency
support PSUs are always switched by the integration itself.

Two things worth knowing:

- **Single instance:** one Battery Manager entry per Home Assistant
  installation — adding a second one is refused in the config flow.
- **Everything stays editable:** the options flow re-opens the base
  dimensions (battery capacity/SOC limits, PV model, charger/inverter power
  and efficiencies) plus all tuning sections *after* setup — sub-entries and
  learned state are kept, no delete-and-recreate needed.

## Battery Manager in the sidebar

The page appears when the integration entry loads. There is no separate
frontend package or dashboard YAML to install. Open one of these paths
on your Home Assistant server or use a compact dashboard card.

| Page | Home Assistant path | What to check |
|---|---|---|
| Overview | `/battery-manager` | Current power flow, battery levels, upcoming actions, forecast minimum and today’s balance |
| Planning | `/battery-manager/plan` | Move the cursor across the SOC, consumption, solar, price and switching tracks |
| Devices | `/battery-manager/devices` | Find a device by name or ID, inspect the cascade path and open HA entity details |
| Grid charging | `/battery-manager/charge` | Check an existing request or preview a new charge for an eligible battery |
| Operation | `/battery-manager/operations` | Check automation, vacation mode, history, diagnostics and maintenance |

On narrow screens, open **More** for the remaining sections.
Available views and controls depend on your setup and HA permissions.
Read access to the forecast sensor includes the plan in its attributes.
Detailed appliance history also requires access to the appliance sensors and
their sources. Switches and buttons require control permission. Only admins
can preview, start, change or cancel grid charging.

In **Planning**, select a time by tapping a track or use the arrow keys
when the chart has focus. Links between planning views carry the instant
in `?at=` as Unix milliseconds. A dash marks a missing value. The price
track uses spot prices in €/MWh. Check the tariff and estimated cost in the
charging preview. A planned switch or accepted request still needs device
feedback to confirm operation.

The page and cards update together with the integration. After updating,
restart HA and refresh any open browser or companion app page. If the
sidebar entry is missing, check that the integration loaded, the sidebar
item is visible and another dashboard does not already use
`/battery-manager`. An existing page at that path is left intact.

## Dashboard cards (bundled)

All five Lovelace cards register automatically. Since **0.87.0**, a new or
existing card with no `view` setting uses `view: compact`. It shows key
values and alerts. Tap it to open the corresponding section below.

| Compact card | Destination |
|---|---|
| Forecast | `/battery-manager/plan` |
| Consumption | `/battery-manager/plan/consumption` |
| Loads | `/battery-manager/devices/loads` |
| Cascades | `/battery-manager/devices/cascades` |
| Appliances | `/battery-manager/devices/appliances` or the individual device when exactly one is selected |

To restore the previous detailed layout on a particular card, edit it and
choose **Card view → Full**, or add `view: full` alongside `type` in its
YAML. Keep the existing entity, filters and title. Choose **Compact** or
remove `view` to switch back. The following descriptions and examples
use the full view.

- **Battery Manager Forecast** renders the planned SOC trajectory, the
  inverter threshold T* outside active reserve mode, the technical inverter
  floor, the reserve decision and its horizon, the per-load surplus schedule
  and any detected appliance runs (washer, dishwasher, …), all from
  `sensor.…_soc_forecast`. Storage cascades appear as one black-box timeline
  lane containing only their Root-boundary energy per slot.
- **Battery Manager Cascades** renders a separate detailed timeline with rows
  for Root input, charge, discharge and AC output of every storage member plus
  the terminal load. Hovering shows Wh, Root/Aux source and planned SOC change.
- **Battery Manager Consumption** (v0.25.5+) renders the planned
  consumption per hour as stacked bars by voltage level — 230 V AC
  (base + appliances), 48 V, 24 V — with the planned surplus loads as
  their own layer and a total line; the legend carries per-day kWh.
  Bars on the static fallback profile render dimmed.

The SOC chart includes an inverter on/off timeline. Enable **Show 24/48 V
power supplies** directly in the card to add the PSU timelines; set
`show_power_supplies: true` in the editor/YAML to show them by default.
Colour means on, grey means off. **Planned switching times** lists exact periods
in the HA timezone. These are planned states, not confirmed physical operation.
Coordinated support and active reserve retain the planner's five-minute steps
(including partial slots); legacy planning uses its hourly slot resolution.
Older backends without timing data show “No switching forecast”.

To add a card:

- **Easiest (HA 2026.6+):** edit a dashboard → *Add card* → pick the
  `…SOC forecast` sensor — **Battery Manager Forecast** appears as a
  suggestion with a live preview.
- Or search the card picker for *Battery Manager Forecast*, *Battery Manager
  Cascades*, *Battery Manager · Loads* or *Battery Manager Consumption* (listed under *Community*).
- Or via YAML:

  ```yaml
  type: custom:battery-manager-forecast-card
  entity: sensor.battery_manager_soc_forecast
  view: full
  # optional:
  # title: SOC-Prognose
  # hours: 48        # horizon shown (6–96)
  # show_power_supplies: true  # show planned 24/48 V PSU states by default
  ```

  ```yaml
  type: custom:battery-manager-consumption-card
  entity: sensor.battery_manager_soc_forecast
  view: full
  # optional: title / hours as above
  ```

  ```yaml
  type: custom:battery-manager-cascade-card
  entity: sensor.battery_manager_soc_forecast
  view: full
  # optional: title / hours as above
  ```

Standalone surplus loads (including storage loads outside cascades) have their
own card with power/energy forecasts, schedules, planning power, charge targets
and execution reasons:

```yaml
type: custom:battery-manager-loads-card
entity: sensor.battery_manager_soc_forecast
view: full
# optional: title / hours as above
```

Appliances can additionally use an **Active program** sensor to learn separate
energy and duration profiles. **Selected program for preview** is optional and
only affects pre-start planning; it never labels a measured cycle. Unknown
programs fall back to appliance values. See [program learning](docs/F-APPLIANCE-PROGRAMS.md).

If your dashboard **resources** are managed in YAML mode, the card module is
loaded globally instead; no manual resource entry is needed. After an
integration update, reload the browser page (or reset the frontend cache in
the companion app) if the card looks stale.

<details>
<summary>Alternative: ApexCharts card</summary>

The `forecast` attribute also works with the
[ApexCharts card](https://github.com/RomRider/apexcharts-card):

```yaml
type: custom:apexcharts-card
graph_span: 48h
span:
  start: minute
header:
  show: true
  title: SOC-Prognose
yaxis:
  - min: 0
    max: 100
series:
  - entity: sensor.battery_manager_soc_forecast
    name: SOC
    stroke_width: 2
    data_generator: |
      return entity.attributes.forecast.map(p => [new Date(p.t).getTime(), p.soc]);
```

</details>

### Household appliances: status and learned profiles

From 0.47.0, every configured appliance has sensors for operating state, program,
remaining time, finish time, cycle consumption, planning assumptions and learning
status — even with start advice disabled. In full view,
`custom:battery-manager-appliances-card` also shows program profiles, the latest
accepted/rejected observations and their data sources. Select the Battery Manager
entry and optionally individual appliances in the card editor.

Setup, value sources, limitations and migration:
[Appliance visibility](docs/APPLIANCE_VISIBILITY.md).

## Documentation

[Deutschsprachige Anforderungsspezifikation · Systemgrenze, Fachkapitel und Abnahme](docs/anforderungen/README.md)

[**Deutscher Leitfaden für die Seitenleiste und den Betrieb**](docs/BATTERY_MANAGER_GUIDE.md#battery-manager-in-der-seitenleiste) · [Untersuchungen und Aufbewahrung](docs/investigations/README.md).

| Document | What it covers |
|---|---|
| **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** | **Start here.** Code map (core vs HA layer), the coordinator update cycle, and the decision-code glossary. |
| [docs/ALGORITHM.md](docs/ALGORITHM.md) | The planner: threshold search, surplus allocation, appliance advisor, emergency support. |
| [docs/DC_TOPOLOGY.md](docs/DC_TOPOLOGY.md) | The two-bus DC model, the 48 V voltage gate, and the R2/R3 support controllers (F-N3). |
| [docs/CONSUMPTION_FORECAST.md](docs/CONSUMPTION_FORECAST.md) | How the AC/DC consumption profile is learned from recorder history. |
| [docs/LOAD_CONTROL.md](docs/LOAD_CONTROL.md) | Direct charging-path control of surplus loads (powerstations). |
| [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md), [docs/STRATEGY.md](docs/STRATEGY.md) | Historical design records (original requirements and rationale). |

## Development & testing

Setup once — either reopen the repo in the [devcontainer](.devcontainer/)
(everything installs itself), or locally with [uv](https://docs.astral.sh/uv/):

```bash
uv sync --group dev   # .venv from uv.lock — the single source of truth, incl. CI

# Core suite (pure Python, runs anywhere incl. Windows):
uv run pytest tests/core -p no:homeassistant

# Full suite incl. Home Assistant layer (needs Linux/WSL — the HA test
# helpers do not install on Windows):
uv run pytest tests -n 4 --dist=loadscope

uv run ruff check custom_components tests
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the full workflow (golden snapshots,
versioning, pre-commit, type checking for the entire integration) and
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

The simulation core (`custom_components/battery_manager/core/`) is free of
Home Assistant imports and side effects: frozen dataclasses in, frozen
dataclasses out. All planner behaviour is covered by scenario tests in
`tests/core/` — including a regression test for the historic bug where the
additional load was activated at night on the promise of tomorrow's sun.

### Charging-path control (powerstations)

A surplus load can optionally reference an input-plug switch and a
charge-enable entity; the integration then switches charging directly
(make-before-break with your passthrough-powered output loads, see
[docs/LOAD_CONTROL.md](docs/LOAD_CONTROL.md)). The last known SOC of a
sleeping powerstation is cached and survives restarts.

### Debug export

Two services, `battery_manager.export_hourly_details` (the last plan's hourly
table, or JSON lines with `as_table: false`) and
`battery_manager.export_learned_profiles`, write into the integration's own
export directory **`<config>/battery_manager/`**. The allowed extensions
are `.txt` and `.json`. Traversal, hidden files and links outside the export
directory produce an action error.

With **`download: true`**, open the notification using the same signed-in
Home Assistant account that created the export. The link expires after one
hour, including across restarts. An action without a user context always
writes privately. No new files are served under `/local/`. Check any old
files in `www/battery_manager` manually before deleting them. Their owner
cannot be inferred from their name.

### Presence and vacation

Presence detection is off by default. Observe records decisions until you
change the mode. It never switches profiles. Automatic starts with a new
door cycle. A short absence is tracked separately after 15 quiet minutes.
After twelve hours the vacation profile applies from departure. A visit
ending within 30 minutes preserves vacation once the home is quiet again.
The three times can be adjusted. Choose Supporting for pet activity.
Manual vacation choices take precedence. See the [operator guide](docs/BATTERY_MANAGER_GUIDE.md).

## License

MIT — see [LICENSE](LICENSE).

## Upgrade to 0.46.0

Requires Home Assistant **2026.8.0**. Existing entity IDs, service names and card
configurations remain valid. Load pauses now stop after remaining minimum runtime
without waiting for a successful forecast; device feedback confirms switching.
Operating archives migrate to segmented schema 2 so timezone changes preserve old
daily reports. See [current contracts and migration](docs/CURRENT_CONTRACTS.md)
and the [review implementation record](docs/REVIEW_0.46.0.md).

## Upgrade to 0.47.0

The new appliance sensors/card expose observations and learned profiles even
before the first valid plan. See [appliance visibility](docs/APPLIANCE_VISIBILITY.md).

The original 0.47.0 reserve policy prioritized battery-powered DC consumption
and limited preparation to today and tomorrow. Since 0.53.0, the entire
available forecast horizon applies; 0.56.0 adds PV priority and budget-neutral
DC market placement. Protection
thresholds remain unchanged. Historical holding values no longer override PSU
protection or authorize discharge. Old automatic high-SOC PSU holding requests
are reconciled through the existing confirmed source-transfer sequence.
The forecast card explains the actual reserve decision instead of presenting
T* as a target. See [reserve behavior and migration](docs/F-RESERVE-DC-FIRST.md).

## PV priority and DC market supply in 0.56.0

Automatic DC supply follows usable PV first and places already permitted battery
energy in market peaks. High prices create no extra discharge budget. Source
transitions recheck the current plan, fresh measurements and protection before
removing the old source. Duplicate actor assignments raise a Home Assistant
repair issue and block affected optional loads. See the
[DC feature contract](docs/F-DC-PV-MARKET.md) and
[release verification](docs/RELEASE_CANDIDATE_0.56.0.md).

Diagnostics and planner recordings contain entity names, SOC, power, learned
consumption, load runtimes and household activity patterns. Review these files
before sharing them publicly; automatic secret redaction does not anonymize
household behaviour. Deployment and live acceptance follow separately via HACS.
