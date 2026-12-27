"""A print job without a duration must not break any page, report or export."""

# pylint: disable=protected-access,redefined-outer-name

import csv
import inspect
import io
import os
import sqlite3
from unittest import mock

import pytest

from octoprint_PrintJobHistoryExtended import PrintJobHistoryExtendedPlugin as Plugin
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel

API = "octoprint_PrintJobHistoryExtended.api.PrintJobHistoryExtendedAPI"
TABLE_QUERY = {
    "from": 0,
    "to": 10,
    "sortColumn": "printStartDateTime",
    "sortOrder": "desc",
    "filterName": "all",
    "startDate": "",
    "endDate": "",
}


@pytest.fixture
def get(plugin, request_context):
    """Call a GET route as a user with all permissions; returns its answer."""

    def call(handler, *args, **query):
        with mock.patch(API + ".Permissions"), request_context(query=query):
            response = inspect.unwrap(getattr(Plugin, handler))(plugin, *args)
            text = response.get_data(as_text=True)
        return response.get_json() if response.is_json else text

    return call


# SQLite also keeps an empty text in the column.
@pytest.fixture(params=[None, ""])
def databaseId(plugin, store_job, request):
    """A job with a duration of an hour and one without; returns the id of the latter."""
    store_job(fileName="Hour.gcode", start="10.03.2024 10:00", end="10.03.2024 11:00")
    databaseId = store_job(
        fileName="Unknown.gcode", start="11.03.2024 10:00", end="11.03.2024 11:00"
    )
    plugin._databaseManager.getDatabase().execute_sql(
        "UPDATE " + PrintJobModel._meta.table_name + " SET duration = ?"
        " WHERE databaseId = ?",
        (request.param, databaseId),
    )
    return databaseId


def test_the_table_shows_no_duration(get, databaseId):
    jobs = get("get_printjobhistoryextendedByQuery", **TABLE_QUERY)["allPrintJobs"]

    assert [(job["fileName"], job["durationFormatted"]) for job in jobs] == [
        ("Unknown.gcode", ""),
        ("Hour.gcode", "1h0m0s"),
    ]
    assert get("get_printJob", databaseId)["durationFormatted"] == ""


def test_the_reports_show_no_duration(get, databaseId):
    single = get("get_createSinglePrintJobReport", str(databaseId))
    multi = get("get_createMultiPrintJobReport", **TABLE_QUERY)

    assert "Unknown.gcode" in single
    assert "<div>Duration: </div>" in single
    assert "<div>Duration: </div>" in multi
    assert "<div>Duration: 1h0m0s</div>" in multi


def test_the_sums_count_it_as_zero(get, databaseId):
    statistic = get("get_statisticByQuery", **TABLE_QUERY)
    days = {"startDay": "2024-03-10", "endDay": "2024-03-11"}

    assert (statistic["printJobCount"], statistic["duration"]) == (2, "1h0m0s")
    assert get("get_printCalendar", mode="days", **days)["totals"]["duration"] == 3600
    assert len(get("get_printCalendar", mode="jobs", **days)["jobs"]) == 2


def test_the_export_leaves_it_out(get, databaseId):
    rows = csv.DictReader(io.StringIO(get("get_exportPrintJobHistoryData", "CSV")))

    assert {row["File Name"]: row["Duration"] for row in rows} == {
        "Unknown.gcode": "-",
        "Hour.gcode": "1h0m0s",
    }


def test_the_export_of_the_old_plugin_leaves_it_out(plugin, get):
    folder = os.path.join(plugin.get_plugin_data_folder(), "..", "printhistory")
    os.makedirs(folder)
    history = sqlite3.connect(os.path.join(folder, "history.db"))
    history.execute(
        "CREATE TABLE print_history(fileName TEXT, printTime REAL, success INTEGER, "
        "timestamp REAL)"
    )
    history.execute("INSERT INTO print_history VALUES('Old.gcode', NULL, 1, 1700000000)")
    history.commit()
    history.close()

    text = get("get_exportPrintJobHistoryData", "legacyPrintHistory")

    (row,) = csv.DictReader(io.StringIO(text))
    assert (row["File Name"], row["Duration"]) == ("Old.gcode", "-")
