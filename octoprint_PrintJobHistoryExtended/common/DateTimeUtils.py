"""Date and time helpers."""


def calcDurationInSeconds(endDateTime, startDateTime):
    """Return the seconds between two datetimes."""
    duration = (endDateTime - startDateTime).total_seconds()
    return duration
