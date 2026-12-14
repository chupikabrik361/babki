"""Расчёт свободных слотов для записи. Чистые функции без Telegram — легко тестировать."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta


@dataclass(frozen=True)
class Busy:
    start: datetime
    duration_min: int

    @property
    def end(self) -> datetime:
        return self.start + timedelta(minutes=self.duration_min)


def parse_hhmm(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def working_days(today: date, days_ahead: int, work_days: list[int]) -> list[date]:
    """Рабочие дни, начиная с сегодняшнего, в пределах days_ahead дней."""
    days = (today + timedelta(days=i) for i in range(days_ahead))
    return [d for d in days if d.weekday() in work_days]


def free_slots(
    day: date,
    duration_min: int,
    work_start: time,
    work_end: time,
    step_min: int,
    busy: list[Busy],
    now: datetime,
) -> list[datetime]:
    """Время начала, на которое услуга длиной duration_min помещается до закрытия
    и не пересекается с уже занятыми интервалами. Прошедшее время не предлагается."""
    slot = datetime.combine(day, work_start)
    close = datetime.combine(day, work_end)
    length = timedelta(minutes=duration_min)
    result = []
    while slot + length <= close:
        end = slot + length
        if slot > now and all(end <= b.start or slot >= b.end for b in busy):
            result.append(slot)
        slot += timedelta(minutes=step_min)
    return result
