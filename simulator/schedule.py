"""Feeding schedule in local time."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

TIMEZONE = ZoneInfo("Europe/Amsterdam")
MIN_GAP_MINUTES = 5
MINUTES_PER_DAY = 24 * 60


@dataclass(frozen=True, order=True)
class Feeding:
    """A scheduled feeding, in Unix seconds."""

    start: int
    end: int


def _to_minutes(moment: str) -> int:
    return int(moment[:2]) * 60 + int(moment[3:])


def check_schedule(schedule: list[str], duration_min: int) -> str | None:
    """Return why the schedule is refused, or None if it is fine."""
    minutes = [_to_minutes(moment) for moment in schedule]
    if minutes != sorted(set(minutes)):
        return "invalid_schedule"
    following = [*minutes[1:], minutes[0] + MINUTES_PER_DAY]
    if any(
        later - earlier < duration_min + MIN_GAP_MINUTES
        for earlier, later in zip(minutes, following, strict=True)
    ):
        return "overlap"
    return None


def _start(day: date, moment: str) -> int:
    """Return the start, moving a time skipped by DST to the end of the gap."""
    local = datetime.combine(day, time.fromisoformat(moment), TIMEZONE)
    actual = local.astimezone(UTC).astimezone(TIMEZONE)
    if actual.replace(tzinfo=None) != local.replace(tzinfo=None):
        local = actual.replace(minute=0)
    return int(local.timestamp())


def feedings_between(
    schedule: list[str], duration_min: int, start: float, end: float
) -> list[Feeding]:
    """Return feedings that start after start, up to and including end."""
    day = datetime.fromtimestamp(start, TIMEZONE).date()
    last_day = datetime.fromtimestamp(end, TIMEZONE).date()
    starts = set()
    while day <= last_day:
        starts.update(_start(day, moment) for moment in schedule)
        day += timedelta(days=1)
    return [
        Feeding(moment, moment + duration_min * 60)
        for moment in sorted(starts)
        if start < moment <= end
    ]
