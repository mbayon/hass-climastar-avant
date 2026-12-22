# Climastar Avant WiFi for Home Assistant

Control Climastar Avant WiFi electric heaters from Home Assistant. The integration connects to the same cloud service as the official Climastar Avant WiFi app, discovers the account's gateways and heaters automatically, and exposes each installed heater as a native climate entity.

No API key, gateway ID, serial number, or developer credentials are required.

> [!WARNING]
> This is an independent community integration. It is not affiliated with or endorsed by Climastar.

## What it provides

- A `climate` entity for every installed heater, with current temperature, target temperature, 0.5 °C setpoint steps, and live **Heating** / **Idle** state.
- Automatic discovery of multiple gateways and heaters in one account.
- Cloud-push updates with reconnect handling for heater state; the cumulative energy sensor makes one hourly history request.
- Sensible availability: a disconnected gateway or a lost/uninstalled heater becomes unavailable without deleting its entity history.
- An Energy Dashboard-compatible cumulative **Energy consumption** sensor for every heater, plus diagnostic sensors for PCB temperature, rated power, duty, and error code.
- Window-open and presence binary sensors when the heater reports those values.
- Configuration switches for Window mode and True Radiant where the heater supports them.
- Weekly schedule selectors for each heater: choose a day, hour, then Frost, Eco, or Comfort. The full vendor program is validated before a single-hour change is submitted.
- Optional weekly grid, bulk schedule action and native heater settings.
- Home Assistant UI configuration and reauthentication.

## Important behavior

**Auto** runs the heater's own program. **Heat** holds a manual target. The separate heating/idle action reports actual demand. Home Assistant has no Manual HVAC mode. Presets would duplicate the same choice, so version 0.3 removes them. Replace calls to `climate.set_preset_mode` with `climate.set_hvac_mode` using `auto` or `heat`. Setting a temperature selects manual control. A temporary override reports Heat with `native_mode: modified_auto`.

### Choose one schedule owner

For a schedule that continues with Home Assistant offline, use Auto and the weekly grid below. Editing still requires cloud access.

For occupancy or room-based control, create a [Schedule helper](https://www.home-assistant.io/integrations/schedule/) and draw weekly blocks. Set Additional data on each block to e.g. `temperature: 21.5` in Home Assistant units. Import [the automation blueprint](heating-schedule.yaml) and select one heater, the helper and an outside-block target. Repeat per heater. The automation applies on startup, availability recovery and block changes including adjacent blocks. Missing block temperatures skip the write. A manual adjustment lasts until the next trigger. If Home Assistant or the cloud goes offline, the last manual target may persist. Disable the automation and select Auto to return to the heater program.

### Weekly grid and automation API

Register `/climastar_avant/week.js` as a JavaScript module in Dashboard resources after restarting Home Assistant. Reload the browser and add a Manual card with your heater ID.

```yaml
type: custom:climastar-week
entity: climate.example_heater
```

Choose Frost, Eco or Comfort and tap hour cells. Copy a source day to any destination buttons. Discard cancels the draft. Save week submits a single program. The editor uses the heater clock and checks for intervening push updates before writing. There is no cross-client transaction.

Other clients can read `weekly_program` on the climate entity and call `climastar_avant.set_week` targeting it with a modified copy as `program` and the original as `expected`. Keys are strings 0 (Sunday) through 6, each containing 24 integers from midnight. 0 means Frost, 1 Eco and 2 Comfort. `program_temperatures` follows that order in `program_units`. Only complete hourly schedules are supported.

### Heater configuration

Model 0308 exposes configuration entities when the fields are present. Use number.set_value for Frost, Eco, Comfort, maximum temperature and away reduction in Celsius. Keep Frost below Eco below Comfort. Numeric controls require Celsius on the device. Changing the maximum enables the cap. Disabling it clears the limit and enabling it again sets 30 °C. Select entities control priority, units and PID or hysteresis. Switches cover keypad lock, temperature limit, window detection and True Radiant (adaptive start). Wait for confirmation before another edit. Boost, presence, runback and adaptive start activity appear as climate attributes where reported. Firmware support varies.

The integration deliberately does **not** run a thermostat or heating strategy of its own. Use Home Assistant automations, schedules, window sensors, occupancy sensors, weather, or an external thermostat to decide when and how to change a heater's target temperature.

## Weekly schedule

Each heater has **Schedule day**, **Schedule hour**, and **Scheduled mode** select entities. Pick a day, then an hour, then choose Frost, Eco, or Comfort for that slot. Sunday is day 0 in the vendor program. The selected day and hour are interface state and reset to Sunday 00:00 when Home Assistant restarts. The mode value follows the latest accepted write and subsequent cloud push update.

The integration submits the entire seven-day program because that is the official app's verified write format. It refuses to write when the program is incomplete or contains an unknown value. Home Assistant serializes its own edits per heater, but simultaneous edits in the Climastar app can still conflict; avoid editing from both at once. The cloud's subsequent push update remains authoritative. Schedule changes take effect when the heater is in Auto.

The original selectors remain available for existing dashboards.

## Energy Dashboard

Every heater provides a native cumulative `Energy consumption` sensor in kWh, sourced from the same hourly counter used by the official Climastar app. It has Home Assistant's `total_increasing` energy semantics, so it can be added directly as an individual device in **Settings → Dashboards → Energy**. The first reading is requested during discovery. The value refreshes hourly and is consumption history, not a live electrical-power measurement.

## Not supported yet

The following controls are intentionally absent because their cloud write behavior has not been verified:

- Copy Day, away mode, and Frost/Eco/Comfort temperature editing
- Boost and lock configuration
- Power-limit configuration
- A separate heater power-off control

Reliability takes priority over presenting controls that may not operate safely or as expected.

## Installation

### HACS

1. In Home Assistant, open **HACS → Integrations**.
2. Select the **⋮** menu, then **Custom repositories**.
3. Add `https://github.com/mbayon/hass-climastar-avant` and choose **Integration** as the category.
4. Find **Climastar Avant WiFi** in HACS and select **Download**.
5. Restart Home Assistant.

### Manual installation

1. Copy the `custom_components/climastar_avant` directory from this repository to your Home Assistant configuration directory:

   ```text
   <config>/custom_components/climastar_avant
   ```

2. Restart Home Assistant.

## Initial setup

1. Go to **Settings → Devices & services → Add integration**.
2. Search for **Climastar Avant WiFi**.
3. Enter the email address and password used in the official Avant WiFi app.
4. Home Assistant discovers the gateways and heaters in the account.

Each gateway is added as a Home Assistant device. Each heater is a separate device associated with its gateway. Renaming a heater in the official app does not change its stable Home Assistant identity.

## Updating with HACS

After a new version is merged to the repository's default branch:

1. Open **HACS → Integrations → Climastar Avant WiFi**.
2. Open the **⋮** menu and choose **Update information** to force a GitHub refresh.
3. If an update is offered, select **Redownload**.
4. Restart Home Assistant.

## Reauthentication

If the cloud rejects the saved session or account credentials, Home Assistant creates a reauthentication repair. Open the repair and enter the current Avant WiFi account credentials. You do not need to remove the integration or edit files.

## Troubleshooting

- **Entity unavailable:** Verify the gateway is connected in the official app and that the heater is installed and not marked as lost. A temporary cloud outage also makes entities unavailable while retaining their last known data.
- **Integration is not listed after installation:** Restart Home Assistant. If needed, clear the browser cache before using **Add integration**.
- **Temperature change does not appear immediately:** The REST response is only an acknowledgement; wait for the cloud push update from the heater.

### Debug logging

Add the following to `configuration.yaml`, then restart Home Assistant:

```yaml
logger:
  default: info
  logs:
    custom_components.climastar_avant: debug
```

Debug logging and downloaded diagnostics intentionally omit passwords, access tokens, refresh tokens, authorization headers, and location information. When opening an issue, include the Home Assistant version, integration version, sanitized diagnostics, and relevant debug log lines.

## Support

Please report reproducible problems in the [GitHub issue tracker](https://github.com/mbayon/hass-climastar-avant/issues). Do not include credentials, tokens, HAR files, or private location information in an issue.

### Energy upgrade from 0.3.1 and earlier

Earlier versions counted 1,000 counter steps as 0.1 kWh. Starting with 0.3.2,
each 1,000 Wh increase adds 1 kWh. For a registered heater the first successful
sample establishes a baseline at the old scale. This includes any usage up to
that sample. Subsequent readings count at the corrected rate. A new heater
starts at the vendor counter in kWh.

Existing entity IDs and recorder statistics stay in place. Earlier days remain
underreported. Compare changes over complete days after the upgrade, since
the displayed cumulative value includes the old baseline. Hourly sampling can
shift some usage across midnight.

Back up Home Assistant including the recorder and integration storage before
upgrading. Keep the per-heater checkpoints with the corresponding history.
A downgrade to the old conversion can look like a meter reset. If a rollback
is necessary, avoid publishing old-scale readings into the corrected series.

### Pause heating (0.7.0)

On the planner choose a duration and press **Pause** next to one room.
On the weekly card select 30, 60 or 120 minutes under **Pause heating**.
The heater holds its configured Frost temperature, so it can still heat
if the room becomes very cold. The other rooms and saved program stay
unchanged. Pause can replace a confirmed Boost or calendar target. It
requires Auto otherwise, an unlocked Celsius heater and a closed window.

Press **Resume heating** to return to Auto early. A replaced Boost ends.
Calendar rules apply again on their next check, normally within ten minutes.
Home Assistant persists the deadline across restarts. A disconnected heater
can remain at Frost until HA and the cloud reconnect. Resume before disabling
the integration. A different manual target takes priority.

Automations can call `climastar_avant.pause_heating` with a climate target
and `minutes`, then `climastar_avant.resume_heating` with the same target.
The climate attributes `pause_until` and `pause_target` show an active hold.

### Temporary Comfort and recovery

The weekly card offers 30, 60 and 120 minute holds for Celsius heaters in
Auto. Select **End boost** to resume the schedule early. Automations can call
`climastar_avant.boost` with a climate target and `minutes`, or
`climastar_avant.cancel_boost` with the same target. These actions leave the
weekly program intact. Refresh the browser after updating the card.

Home Assistant runs the timer. The heater holds its saved Comfort target in
manual mode while disconnected. Keep HA running and the heater online.
The integration persists the deadline and checks every 30 seconds, including
after restart. It attempts to resume Auto when overdue or on window detection.
A different manual target takes precedence. An identical manual target in
the vendor app is indistinguishable from an active hold. Select Auto before
disabling the integration during a boost.

The climate attribute `comfort_recovery` tracks observations while the target
matches Comfort, including scheduled periods. It shows the starting heater
reading, target and minutes to first reach target minus 0.5 °C. Opening the
card midway through a period shows the observations since the integration
started tracking it. Restarting HA starts a new measurement. The last period
remains visible until the next one. Use the climate history for earlier days.

### Automation targets and heating analytics (0.5.0)

Use `climastar_avant.temporary_target` with a Celsius climate entity, a
`temperature` in 0.5 °C steps and an offset-aware ISO 8601 `until` within the
next 32 days. For example, an automation can request a two-hour Eco period.

```yaml
action: climastar_avant.temporary_target
target:
  entity_id: climate.example
data:
  temperature: 17
  until: "{{ (now() + timedelta(hours=2)).isoformat() }}"
```

Omit both data fields to release only an automation hold. Automations share
one hold per heater. Use a single controller. Normal manual choices and
timed boosts take precedence. Check `temporary_target` and
`temporary_target_until` on the climate entity. Identical retries do not send
the target again. Later deadlines renew within the last 15 minutes.
Expiry is managed by Home Assistant and requires connectivity to resume Auto.
Release active holds before uninstalling. The heater week stays intact.

From 0.7.2, if Auto still reports the requested target at an hourly change,
the integration monitors it instead of sending a same-temperature Manual
command. This avoids recalling a previously saved manual temperature.
While `temporary_target_monitoring` is true the room remains in Auto.
If the reported Auto target changes during the hold, the next 30-second
check applies the calendar target. A manual selection takes precedence.
The planner distinguishes monitoring Auto from a calendar-requested manual
hold. If a separate manual setting is already active, return the heater to
Auto to allow the next calendar check to take effect.

Register the existing `/climastar_avant/week.js` module once and refresh the
browser. Add this optional card to a dashboard.

```yaml
type: custom:climastar-analytics
price: sensor.hourly_price
rooms:
  - name: Example
    climate: climate.example
    energy: sensor.example_energy_consumption
```

The card uses local Recorder history for today and the six previous days.
It expects Celsius climates, cumulative kWh sensors and an hourly €/kWh
price. It uses the home time zone, refreshes today every five minutes and
does not create new statistics. Energy belongs to the day of the reported
increment. Cost estimates use the price 30 minutes before that report,
clamped to the start of the selected day. Delays, outages, midnight and
older incorrectly scaled readings affect the estimates. Missing starting
totals and counter resets suppress energy totals. Missing prices suppress
affected costs. Heater hours sum reported heating durations, including
simultaneous heating. Comfort metrics use periods when the actual target
matches the configured Comfort level. No calendar data goes into this card.

### Optional heating calendar

Import [the automation blueprint](blueprints/heating_calendar.yaml) through
**Settings → Automations & scenes → Blueprints → Import blueprint** using the
GitHub file URL, then create an automation from it. For private installations
copy the file to `config/blueprints/automation/climastar_avant/` and reload
automations. Requires 0.5.0 or later, Celsius heaters and a trusted calendar
supporting `calendar.get_events`. Anyone who can add matching events can
influence heating, including through accepted invitations.

Pick a calendar and assign each heater to at most one room group. Open
**Event titles**, **Weekly routine** and **Extra Comfort** to adjust the
defaults. Edit the same automation later to change calendars or labels.
Use distinct titles, ignoring case and surrounding spaces. Blank or duplicate
titles and duplicate heater assignments stop the automation.

- Trip and Away apply the heater's Eco target to every selected room.
- On workdays, a shared holiday uses a chosen day's saved living and bedroom
  program. One person on holiday adds morning bedroom and lunchtime living Comfort.
- The office follows its normal program if anyone works at home, otherwise
  it uses Eco on workdays. Home overrides office and leave overrides both.
  Disable person 2 for a one-person household.

Calendar boundaries, startup and ten-minute checks reconcile active events.
Ordinary targets expire after 30 minutes unless renewed. Away targets last
until the event ends, renewed up to 31 days ahead. Allow for calendar sync
and cloud delays. Before removing a heater, disabling the automation or
changing calendars during a trip, release any remaining calendar targets
with the target-only action above. The blueprint disables stored traces to
limit retention of event details. It never rewrites the weekly program.

### Heating planner (0.7.0)

Use the [calendar modes blueprint](blueprints/heating_modes.yaml) for a live plan.
Installed 0.6 blueprints retain their old rules until you switch. Keep a copy
of your settings, import the new blueprint and move your calendar and heaters
to it. Recheck the automation ID in the card after switching. Use one planner per
account. Select the **Climastar heating plan** sensor, a trusted calendar and
each managed heater once. Disable the previous calendar automation when
switching. Keep the existing week.js dashboard resource and refresh the browser.

```yaml
type: custom:climastar-planner
entity: sensor.climastar_heating_plan
automation: automation.heating_calendar
first: Person 1
second: Person 2
names:
  climate.study: Study
```

Set `second: false` for one person and disable person 2 in the blueprint.
An optional `edit` key takes the automation config ID for an admin shortcut.
The first check runs at startup, at calendar boundaries or within ten minutes.
The card shows actual temperatures, requested targets and planned reasons.
It can take a cloud update for them to agree. Each preview row begins at
midnight or the latest check today. Later entries show timed changes.

#### Room control badges (0.7.3)

Each room shows who controls its current target. The heating or idle indicator
shows what the radiator is doing right now.

- **Auto** follows the heater’s weekly program. “Calendar · Monitoring Auto”
  means the target already matches the plan. The calendar can take over if it changes.
- **Calendar** means the planner is holding a target until the time shown.
  The heater itself reports Manual (Heat) during this hold. The integration
  checks the reported target before setting `temporary_target_active` to true.
- **Manual** covers a manual setpoint, Boost or Pause. The detail below the
  room name identifies the hold.

Unavailable rooms have no badge. Refresh the dashboard after updating.
Existing planner configuration and automations remain unchanged.

#### Planner labels (0.7.1)

Each person has one status, **Home working**, **Home holidays** or **Away**.
The household heading reflects the people at home. Mixed forecast entries list
Person 1 first. The planner still accepts existing calendar titles, automation
inputs and service keys. If you have other automations matching the plan
sensor's text, update them to use the new labels. No blueprint reimport is
required for this patch.

#### Calendar phrases

In the automation editor, add exact titles to six lists. Press Enter after each
phrase. Matching ignores case and surrounding spaces. Leave unused lists empty.
Blank or repeated entries stop processing. Use a recurring calendar event for
regular days away. A person without an event is working at home by default.
Away wins over a holiday at home. No explicit Home event is needed.

| Who is home | Heating |
| --- | --- |
| Only workers | Normal weekly programs, including weekends |
| Only people on holiday | Selected holiday weekday for living areas and bedrooms. The office uses the Away rule |
| A worker and a person on holiday | Normal programs plus configured bedroom and living area Comfort windows |
| Nobody | Each heater follows its own week with Comfort replaced by Eco. Frost stays Frost |

The updated blueprint leaves Auto in place whenever the saved hourly profile
matches the requested one, including Away. This avoids switching to Manual
and recalling a different manual temperature. Native adaptive start can still
preheat before a scheduled Comfort slot. A Comfort slot during Away requires
a temporary Eco target. Existing installations must update the imported
blueprint and reload automations to pick up this change.

The Away rule can target 5 °C during Frost hours. There is no Eco minimum.
Additional heaters participate only when everyone is away. Manual holds and
boosts win. No weekly schedules are rewritten. The plan is checked every
ten minutes with renewable 30-minute holds, subject to calendar sync and HA
and cloud availability. The card identifies True Radiant preheating, which
may start before the displayed target rises.

Choose Everyone away and optionally enter a local return time. All other
choices expire at midnight. A new dashboard choice replaces the last one.
Resume calendar clears the dashboard choice only. Active calendar events
still apply. Overrides restore on restart. The planner stores no event text
in the sensor but does expose occupancy patterns to sensor readers and history.

The existing `climastar_avant.choose_plan` service accepts `calendar`, `both`
(everyone on holiday), `first_off` or `second_off` (holiday at home),
`first_away`, `second_away`, or `away` with optional `until`. Legacy `trip`
with `until` remains supported. The new blueprint calls `refresh_modes`.
