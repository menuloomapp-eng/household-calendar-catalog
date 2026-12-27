"""Write large_2000.ics: 2,000 timed and all-day test events (run: python make_large_fixture.py)."""

from datetime import date, timedelta
from pathlib import Path

lines = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//Hearth Test//Fixtures//EN",
    "X-WR-CALNAME:Test 2000 events",
]
start = date(2027, 1, 1)
for n in range(2000):
    day = start + timedelta(days=n // 4)
    lines += ["BEGIN:VEVENT", f"UID:large-{n:04d}@test.hearth", "DTSTAMP:20261201T000000Z"]
    if n % 4 == 0:
        lines += [f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}"]
    else:
        hour = 8 + (n % 4) * 3
        lines += [f"DTSTART:{day:%Y%m%d}T{hour:02d}0000Z", f"DTEND:{day:%Y%m%d}T{hour + 1:02d}0000Z"]
    lines += [f"SUMMARY:Test event {n + 1}", "END:VEVENT"]
lines.append("END:VCALENDAR")
Path(__file__).with_name("large_2000.ics").write_text("\r\n".join(lines) + "\r\n", encoding="utf-8", newline="")
