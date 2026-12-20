"""Local trip-day boundaries shared by planning and final validation."""


def activity_ends_after_day(start_hour: float, duration_min: int) -> bool:
    # Ignore rounding noise when a fractional hour ends exactly at midnight.
    return start_hour + duration_min / 60 > 24 + 1e-9
