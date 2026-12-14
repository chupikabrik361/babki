from datetime import date, datetime, time

import pytest

from booking_bot.slots import Busy, free_slots, working_days
from booking_bot.storage import SlotTaken, Storage

DAY = date(2026, 12, 15)  # вторник
EARLY = datetime(2026, 12, 14, 9, 0)


def slots(busy=(), now=EARLY, duration=60):
    return free_slots(DAY, duration, time(10), time(13), 30, list(busy), now)


def hhmm(items):
    return [f"{s:%H:%M}" for s in items]


def test_empty_day_fits_until_close():
    assert hhmm(slots()) == ["10:00", "10:30", "11:00", "11:30", "12:00"]


def test_busy_interval_blocks_overlaps_only():
    busy = [Busy(datetime(2026, 12, 15, 11, 0), 60)]
    assert hhmm(slots(busy)) == ["10:00", "12:00"]


def test_past_slots_hidden():
    assert hhmm(slots(now=datetime(2026, 12, 15, 11, 15))) == ["11:30", "12:00"]


def test_working_days_skip_weekend():
    days = working_days(date(2026, 12, 18), 4, [0, 1, 2, 3, 4])  # пт..пн
    assert days == [date(2026, 12, 18), date(2026, 12, 21)]


def test_storage_rejects_double_booking(tmp_path):
    st = Storage(str(tmp_path / "b.db"))
    st.add(1, "A", "cut", datetime(2026, 12, 15, 10, 0), 60, EARLY)
    with pytest.raises(SlotTaken):
        st.add(2, "B", "cut", datetime(2026, 12, 15, 10, 30), 60, EARLY)
    st.add(2, "B", "cut", datetime(2026, 12, 15, 11, 0), 60, EARLY)
    assert len(st.busy_on(DAY)) == 2


def test_cancel_only_own_and_frees_slot(tmp_path):
    st = Storage(str(tmp_path / "b.db"))
    b = st.add(1, "A", "cut", datetime(2026, 12, 15, 10, 0), 60, EARLY)
    assert st.cancel(b.id, user_id=2) is None
    assert st.cancel(b.id, user_id=1).status == "cancelled"
    assert st.busy_on(DAY) == []


def test_reminders_two_stages(tmp_path):
    st = Storage(str(tmp_path / "b.db"))
    b = st.add(1, "A", "cut", datetime(2026, 12, 15, 10, 0), 60, EARLY)
    st.add(1, "A", "cut", datetime(2026, 12, 20, 10, 0), 60, EARLY)
    stages = [24, 2]
    # за 25 часов ещё рано
    assert st.due_reminders(EARLY, stages) == []
    day_before = datetime(2026, 12, 14, 11, 0)
    assert [(x.id, s) for x, s in st.due_reminders(day_before, stages)] == [(b.id, 24)]
    st.mark_reminded(b.id, 24)
    assert st.due_reminders(day_before, stages) == []
    two_hours = datetime(2026, 12, 15, 8, 30)
    assert [(x.id, s) for x, s in st.due_reminders(two_hours, stages)] == [(b.id, 2)]
    st.mark_reminded(b.id, 2)
    assert st.due_reminders(two_hours, stages) == []


def test_late_booking_gets_single_reminder(tmp_path):
    st = Storage(str(tmp_path / "b.db"))
    b = st.add(1, "A", "cut", datetime(2026, 12, 15, 10, 0), 60, EARLY)
    hour_before = datetime(2026, 12, 15, 9, 0)
    assert [(x.id, s) for x, s in st.due_reminders(hour_before, [24, 2])] == [(b.id, 2)]


def test_reschedule(tmp_path):
    st = Storage(str(tmp_path / "b.db"))
    a = st.add(1, "A", "cut", datetime(2026, 12, 15, 10, 0), 60, EARLY)
    st.add(2, "B", "cut", datetime(2026, 12, 15, 12, 0), 60, EARLY)
    st.mark_reminded(a.id, 24)
    # чужую запись перенести нельзя
    assert st.reschedule(a.id, 2, datetime(2026, 12, 15, 14, 0)) is None
    # на занятое время нельзя
    with pytest.raises(SlotTaken):
        st.reschedule(a.id, 1, datetime(2026, 12, 15, 11, 30))
    # сдвиг с пересечением со своим же старым временем можно
    moved = st.reschedule(a.id, 1, datetime(2026, 12, 15, 10, 30))
    assert moved.start == datetime(2026, 12, 15, 10, 30)
    # после переноса напоминания начинаются заново
    day_before = datetime(2026, 12, 14, 11, 0)
    assert [x.id for x, _ in st.due_reminders(day_before, [24, 2])] == [a.id]
