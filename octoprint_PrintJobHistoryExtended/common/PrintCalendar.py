"""Day-by-day view of the print history for the calendar tab.

Days are the server's local calendar days of the print start, the same clock the job
table shows. Pure functions, so the aggregation is tested without a database.
"""

import datetime

DAY_FORMAT = "%Y-%m-%d"
STATUSES = ("success", "failed", "canceled")

# A month view shows up to six whole weeks, a year view one year.
MAX_JOBS_SPAN_DAYS = 62
MAX_DAYS_SPAN_DAYS = 366


def parseDay(text):
    """The date of a "YYYY-MM-DD" text; ValueError for anything else."""
    if not isinstance(text, str):
        raise ValueError("not a day: " + repr(text))
    return datetime.datetime.strptime(text.strip(), DAY_FORMAT).date()


def dayKey(value):
    """Return the calendar day key of a datetime."""
    return value.strftime(DAY_FORMAT)


def dayRange(startDay, endDay):
    """Start of the first day and start of the day after the last, as datetimes."""
    start = datetime.datetime.combine(startDay, datetime.time())
    end = datetime.datetime.combine(endDay, datetime.time()) + datetime.timedelta(days=1)
    return start, end


def checkSpan(startDay, endDay, maxDays):
    """ValueError unless the last day is not before the first and the span fits."""
    if endDay < startDay:
        raise ValueError("endDay is before startDay")
    if (endDay - startDay).days + 1 > maxDays:
        raise ValueError("at most " + str(maxDays) + " days")


def normalizeStatus(status):
    """Success and canceled as they are, anything else counts as failed (like the
    table)."""
    if status in ("success", "canceled"):
        return status
    return "failed"


def _clock(value):
    return value.strftime("%H:%M") if value is not None else None


def jobEntry(job, weight=None):
    """What the calendar needs of one job: no notes, images or slicer settings."""
    return {
        "databaseId": job.databaseId,
        "fileName": job.fileName,
        "day": dayKey(job.printStartDateTime),
        "start": _clock(job.printStartDateTime),
        "end": _clock(job.printEndDateTime),
        "duration": job.duration or 0,
        "status": normalizeStatus(job.printStatusResult),
        "instanceName": job.instanceName,
        "weight": weight,
    }


def emptySummary():
    """Return a day summary with all counts and the duration at zero."""
    summary = dict.fromkeys(STATUSES, 0)
    summary["count"] = 0
    summary["duration"] = 0
    summary["weight"] = 0.0
    return summary


def daySummaries(jobs, weights):
    """Per day: prints by status, print time (seconds) and filament (grams).

    jobs are the models of jobEntry, weights maps a databaseId to its grams.
    """
    summaries = {}
    for job in jobs:
        key = dayKey(job.printStartDateTime)
        summary = summaries.get(key)
        if summary is None:
            summary = summaries[key] = emptySummary()
        summary["count"] += 1
        summary[normalizeStatus(job.printStatusResult)] += 1
        summary["duration"] += job.duration or 0
        summary["weight"] += weights.get(job.databaseId, 0.0)
    return summaries


def totals(summaries):
    """The summaries of all days added up."""
    total = emptySummary()
    for summary in summaries.values():
        for key in total:
            total[key] += summary[key]
    return total
