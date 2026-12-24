"""Session occurrence times in a circle's IANA time zone (P03, BR-009).

A circle cadence is {"frequency": weekly|fortnightly|monthly, "weekday": 0..6 (Monday = 0), "local_time": "HH:MM"}.
Occurrences keep the same LOCAL time across daylight-saving changes; the UTC instant moves instead.

- weekly: every matching weekday.
- fortnightly: every second matching weekday, counted from the circle's most recent non-cancelled session
  (or from the first matching weekday when the circle has none).
- monthly: the first matching weekday of each month.

Local times that do not exist (the spring-forward gap) are refused for explicit requests and skipped for
generated candidates; ambiguous local times (the autumn repeat) use the first occurrence (fold=0).
"""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

UTC = timezone.utc


def _local_time(cadence) -> time:
    hours, minutes = (cadence.get("local_time") or "10:00").split(":")
    return time(int(hours), int(minutes))


def exists(day: date, at: time, zone: ZoneInfo) -> bool:
    """True when the wall-clock time exists on that day (not inside a spring-forward gap)."""
    local = datetime.combine(day, at, tzinfo=zone)
    return local.astimezone(UTC).astimezone(zone).replace(tzinfo=None) == local.replace(tzinfo=None)


def to_utc(day: date, at: time, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, at, tzinfo=zone).replace(fold=0).astimezone(UTC)


def _matches(day: date, cadence, anchor: date | None) -> bool:
    weekday = int(cadence.get("weekday", 2))
    if day.weekday() != weekday:
        return False
    frequency = cadence.get("frequency", "weekly")
    if frequency == "monthly":
        return day.day <= 7
    if frequency == "fortnightly" and anchor is not None:
        return (day - anchor).days % 14 == 0
    return True


def candidates(cadence, zone_name: str, after: datetime, anchor: date | None = None, limit: int = 1,
               taken=frozenset()):
    """Next `limit` occurrence instants (UTC) strictly after `after`, skipping instants in `taken`."""
    zone = ZoneInfo(zone_name)
    at = _local_time(cadence)
    day = after.astimezone(zone).date()
    found = []
    for _ in range(800):                       # covers monthly cadence for well over a year
        if _matches(day, cadence, anchor) and exists(day, at, zone):
            instant = to_utc(day, at, zone)
            if instant > after and instant not in taken:
                found.append(instant)
                if len(found) == limit:
                    break
        day += timedelta(days=1)
    return found


def local_view(instant: datetime, zone_name: str) -> dict:
    local = instant.astimezone(ZoneInfo(zone_name))
    offset = local.utcoffset()
    sign = "-" if offset < timedelta(0) else "+"
    minutes = abs(int(offset.total_seconds())) // 60
    return {"local_start": local.strftime("%Y-%m-%dT%H:%M"),
            "utc_offset": f"{sign}{minutes // 60:02d}:{minutes % 60:02d}", "zone_abbreviation": local.tzname()}
