"""One plan for the automation and dashboard. Times are HA local."""
from datetime import datetime, time, timedelta

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

WORKING = "Home working"
HOLIDAYS = "Home holidays"
AWAY = "Away"

DAYS = "mon tue wed thu fri sat sun".split()
CHOICES = ["calendar", "both", "first_off", "second_off", "first_away", "second_away", "away", "trip"]


def decision(now, rules, events, override):
    tags = {}
    for tag, start, end in events:
        if start <= now.timestamp() < end:
            tags[tag] = max(tags.get(tag, 0), end)
    if override and now.timestamp() < override["end"]:
        choice = override["choice"]
        tags[choice] = max(tags.get(choice, 0), override["end"])
    if "workdays" not in rules:
        return household(now, rules, tags)
    # Keep installed 0.6 blueprints working until their inputs are migrated.
    away = max(tags.get("away", 0), tags.get("trip", 0))
    day = DAYS[now.weekday()]
    work = day in rules["workdays"]
    people = {}
    for key in ["first", "second"] if rules["two_people"] else ["first"]:
        if away:
            status = AWAY
        elif not work or "both" in tags or key + "_off" in tags:
            status = HOLIDAYS
        elif key + "_home" in tags:
            status = WORKING
        elif day in rules["office_" + key] or key + "_office" in tags:
            status = AWAY
        else:
            status = WORKING
        people[key] = status
    roles = dict.fromkeys(("living", "bedroom", "office"), "Week")
    if away:
        roles = dict.fromkeys(roles, "Eco")
        name = "Trip" if "trip" in tags else "Away"
    elif not work:
        name = "Rest day"
    else:
        holidays = list(people.values()).count(HOLIDAYS)
        name = "Workday"
        if WORKING not in people.values():
            roles["office"] = "Eco"
        if holidays == len(people):
            name = HOLIDAYS
            roles["living"] = roles["bedroom"] = rules["source_day"]
        elif holidays:
            name = "One on holiday"
            for room, window in [("living", "lunch"), ("bedroom", "morning")]:
                if (time.fromisoformat(rules[window + "_start"]) <= now.time()
                        < time.fromisoformat(rules[window + "_end"])):
                    roles[room] = "Comfort"
    return dict(name=name, people=people, roles=roles, away_end=away)


def household(now, rules, tags):
    """Choose one of four profiles from people actually at home."""
    keys = ["first", "second"] if rules["two_people"] else ["first"]
    everyone = max(tags.get("away", 0), tags.get("trip", 0))
    people = {}
    ends = []
    for key in keys:
        end = max(everyone, tags.get(key + "_away", 0))
        if end:
            people[key] = AWAY
            ends.append(end)
        elif "both" in tags or key + "_off" in tags:
            people[key] = HOLIDAYS
        else:
            people[key] = WORKING
    roles = dict.fromkeys(("living", "bedroom", "office", "other"), "Week")
    home = set(people.values()) - {AWAY}
    if not home:
        name = "Everyone away"
        roles = dict.fromkeys(roles, "Away")
    elif home == {HOLIDAYS}:
        name = HOLIDAYS
        roles["living"] = roles["bedroom"] = rules["source_day"]
        roles["office"] = "Away"
    elif home == {WORKING}:
        name = WORKING
    else:
        name = "Home working + home holidays"
        for room, window in [("living", "lunch"), ("bedroom", "morning")]:
            if (time.fromisoformat(rules[window + "_start"]) <= now.time()
                    < time.fromisoformat(rules[window + "_end"])):
                roles[room] = "Comfort"
    return dict(name=name, people=people, roles=roles, weekday=(now.weekday()+1)%7,
                away_end=min(ends) if not home else 0)


def forecast(now, rules, events, override):
    """Include timed transitions, even for an absence shorter than an hour."""
    result = []
    boundaries = {stamp for _, start, end in events for stamp in (start, end)}
    if override:
        boundaries.add(override["end"])
    for offset in range(7):
        midnight = datetime.combine(now.date() + timedelta(days=offset), time(), now.tzinfo)
        start = midnight if offset else now
        stop = midnight + timedelta(days=1)
        changes = []
        previous = None
        for stamp in sorted({start.timestamp()} | boundaries):
            if start.timestamp() <= stamp < stop.timestamp():
                at = datetime.fromtimestamp(stamp, now.tzinfo)
                plan = decision(at, rules, events, override)
                label = plan["name"]
                if len(set(plan["people"].values())) > 1:
                    label = " / ".join(plan["people"].values())
                if label != previous:
                    changes.append([at.strftime("%H:%M"), label])
                    previous = label
        result.append([midnight.strftime("%a %d"), changes])
    return result


class HeatingPlan(SensorEntity, RestoreEntity):
    _attr_name = "Climastar heating plan"
    _attr_should_poll = False
    _attr_icon = "mdi:calendar-clock"
    _attr_native_value = "Waiting"

    def __init__(self, entry_id):
        self._attr_unique_id = f"{entry_id}_heating_plan"
        self.override = None
        self.cancel_timer = None
        self._attr_extra_state_attributes = {}

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        choice = last and last.attributes.get("override")
        if choice and choice["end"] > dt_util.utcnow().timestamp():
            self._set(choice)
        self.async_on_remove(self._cancel)

    @callback
    def _cancel(self):
        if self.cancel_timer:
            self.cancel_timer()
            self.cancel_timer = None

    @callback
    def _expire(self, now):
        self.cancel_timer = None
        self._set(None)

    @callback
    def _set(self, choice):
        self._cancel()
        self.override = choice
        if choice:
            self.cancel_timer = async_track_point_in_utc_time(
                self.hass, self._expire, dt_util.utc_from_timestamp(choice["end"])
            )
        self._attr_extra_state_attributes = {
            **self._attr_extra_state_attributes, "override": choice, "pending": True
        }
        self.async_write_ha_state()

    async def async_choose(self, choice, until=None):
        now = dt_util.now()
        if choice == "calendar":
            self._set(None)
            return
        if choice == "trip" or (choice == "away" and until):
            if not until:
                raise HomeAssistantError("Choose a local return date and time")
            end = dt_util.as_local(until) if until.tzinfo else until.replace(tzinfo=now.tzinfo)
        else:
            end = datetime.combine(now.date() + timedelta(days=1), time(), now.tzinfo)
        if not now.timestamp() < end.timestamp() <= (now + timedelta(days=365)).timestamp():
            raise HomeAssistantError("Choose a future return within one year")
        self._set({"choice": choice, "end": end.timestamp()})

    async def async_refresh_modes(self, rules, events):
        """Separate service so deployments can verify blueprint compatibility."""
        await self.async_refresh_plan(rules, events)

    async def async_refresh_plan(self, rules, events):
        now = dt_util.now()
        plan = decision(now, rules, events, self.override)
        self._attr_native_value = plan["name"]
        self._attr_extra_state_attributes = {
            **plan, "override": self.override, "pending": False,
            "updated": now.isoformat(), "hour": now.hour,
            "rooms": {key: rules[key] for key in plan["roles"]},
            "forecast": forecast(now, rules, events, self.override),
        }
        self.async_write_ha_state()
