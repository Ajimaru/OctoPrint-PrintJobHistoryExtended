"""The print calendar: day aggregation, the database query and the two routes."""

import datetime
import json
import logging
import shutil
import tempfile
import unittest
from types import SimpleNamespace

import flask

from octoprint_PrintJobHistoryExtended import DatabaseManager
from octoprint_PrintJobHistoryExtended.api.PrintJobHistoryExtendedAPI import (
    PrintJobHistoryExtendedAPI,
)
from octoprint_PrintJobHistoryExtended.common import PrintCalendar
from octoprint_PrintJobHistoryExtended.models.FilamentModel import FilamentModel
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel


def job(databaseId, start, status="success", duration=600, instanceName="K9"):
    return SimpleNamespace(
        databaseId=databaseId,
        fileName="part_%d.gcode" % databaseId,
        printStartDateTime=start,
        printEndDateTime=start + datetime.timedelta(seconds=duration),
        duration=duration,
        printStatusResult=status,
        instanceName=instanceName,
    )


class TestPrintCalendarFunctions(unittest.TestCase):
    def test_a_day_is_read_from_yyyy_mm_dd_only(self):
        self.assertEqual(datetime.date(2026, 12, 4), PrintCalendar.parseDay("2026-12-04"))
        for bad in (None, "", "04.12.2026", "2026-13-01", "2026-12-04T10:00"):
            with self.assertRaises(ValueError):
                PrintCalendar.parseDay(bad)

    def test_the_range_runs_from_midnight_to_the_midnight_after_the_last_day(self):
        start, end = PrintCalendar.dayRange(
            datetime.date(2026, 11, 30), datetime.date(2026, 12, 31)
        )
        self.assertEqual(datetime.datetime(2026, 11, 30), start)
        self.assertEqual(datetime.datetime(2027, 1, 1), end)

    def test_the_span_is_checked(self):
        first = datetime.date(2026, 1, 1)
        PrintCalendar.checkSpan(first, first, 1)
        PrintCalendar.checkSpan(first, datetime.date(2026, 3, 3), 62)
        with self.assertRaises(ValueError):
            PrintCalendar.checkSpan(first, datetime.date(2026, 3, 4), 62)
        with self.assertRaises(ValueError):
            PrintCalendar.checkSpan(first, datetime.date(2025, 12, 31), 62)

    def test_unknown_states_count_as_failed_like_in_the_table(self):
        self.assertEqual("success", PrintCalendar.normalizeStatus("success"))
        self.assertEqual("canceled", PrintCalendar.normalizeStatus("canceled"))
        self.assertEqual("failed", PrintCalendar.normalizeStatus("failed"))
        self.assertEqual("failed", PrintCalendar.normalizeStatus(None))

    def test_a_job_entry_carries_only_what_the_calendar_shows(self):
        entry = PrintCalendar.jobEntry(
            job(7, datetime.datetime(2026, 12, 4, 23, 10), duration=4860), 31.0
        )
        self.assertEqual(
            {
                "databaseId": 7,
                "fileName": "part_7.gcode",
                "day": "2026-12-04",
                "start": "23:10",
                "end": "00:31",
                "duration": 4860,
                "status": "success",
                "instanceName": "K9",
                "weight": 31.0,
            },
            entry,
        )

    def test_days_add_up_their_prints_and_the_totals_add_up_the_days(self):
        jobs = [
            job(1, datetime.datetime(2026, 12, 4, 8, 30), duration=100),
            job(2, datetime.datetime(2026, 12, 4, 19, 2), "canceled", 50),
            job(3, datetime.datetime(2026, 12, 4, 23, 59), "failed", 10),
            job(4, datetime.datetime(2026, 12, 5, 0, 0), duration=1),
        ]
        summaries = PrintCalendar.daySummaries(jobs, {1: 96.0, 2: 14.0, 4: 2.5})
        self.assertEqual(["2026-12-04", "2026-12-05"], sorted(summaries))
        day = summaries["2026-12-04"]
        self.assertEqual(
            (3, 1, 1, 1), (day["count"], day["success"], day["failed"], day["canceled"])
        )
        self.assertEqual(160, day["duration"])
        self.assertEqual(110.0, day["weight"])
        total = PrintCalendar.totals(summaries)
        self.assertEqual(4, total["count"])
        self.assertEqual(2, total["success"])
        self.assertEqual(161, total["duration"])
        self.assertEqual(112.5, total["weight"])

    def test_no_prints_make_empty_totals(self):
        self.assertEqual(0, PrintCalendar.totals({})["count"])


class TestPrintCalendarDatabase(unittest.TestCase):
    def setUp(self):
        self.location = tempfile.mkdtemp()
        self.databaseManager = DatabaseManager(logging.getLogger("testLogger"), False)
        self.databaseManager.initDatabase(self.location, lambda a, b: None)

    def tearDown(self):
        self.databaseManager.closeDatabase()
        shutil.rmtree(self.location)

    def insert(self, start, instanceName="K9", status="success", weights=None):
        printJob = PrintJobModel()
        printJob.fileName = "part.gcode"
        printJob.fileOrigin = "local"
        printJob.printStartDateTime = start
        printJob.printEndDateTime = start + datetime.timedelta(minutes=10)
        printJob.duration = 600
        printJob.printStatusResult = status
        printJob.instanceName = instanceName
        for toolId, weight in (weights or {}).items():
            filament = FilamentModel()
            filament.toolId = toolId
            filament.usedWeight = weight
            printJob.addFilamentModel(filament)
        return self.databaseManager.insertPrintJob(printJob)

    def load(self, startDay, endDay, instanceName="all"):
        return self.databaseManager.loadCalendarJobs(
            PrintCalendar.parseDay(startDay), PrintCalendar.parseDay(endDay), instanceName
        )

    def test_both_midnights_belong_to_their_own_day(self):
        before = self.insert(datetime.datetime(2026, 12, 3, 23, 59, 59))
        first = self.insert(datetime.datetime(2026, 12, 4, 0, 0, 0))
        last = self.insert(datetime.datetime(2026, 12, 4, 23, 59, 59))
        self.insert(datetime.datetime(2026, 12, 5, 0, 0, 0))
        jobs, _ = self.load("2026-12-04", "2026-12-04")
        self.assertEqual([first, last], [j.databaseId for j in jobs])
        jobs, _ = self.load("2026-12-03", "2026-12-04")
        self.assertEqual([before, first, last], [j.databaseId for j in jobs])

    def test_the_instance_filter_applies_and_all_shows_every_instance(self):
        self.insert(datetime.datetime(2026, 12, 4, 8, 0), "K9")
        u1 = self.insert(datetime.datetime(2026, 12, 4, 9, 0), "U1")
        jobs, _ = self.load("2026-12-04", "2026-12-04", "U1")
        self.assertEqual([u1], [j.databaseId for j in jobs])
        self.assertEqual(2, len(self.load("2026-12-04", "2026-12-04", "all")[0]))
        self.assertEqual(2, len(self.load("2026-12-04", "2026-12-04", "")[0]))

    def test_the_filament_of_a_job_is_counted_once(self):
        recorded = self.insert(
            datetime.datetime(2026, 12, 4, 8, 0),
            weights={"tool0": 10.0, "tool1": 5.0, "total": 15.0},
        )
        imported = self.insert(
            datetime.datetime(2026, 12, 4, 9, 0), weights={"total": 7.0}
        )
        bare = self.insert(datetime.datetime(2026, 12, 4, 10, 0))
        _, weights = self.load("2026-12-04", "2026-12-04")
        self.assertEqual(15.0, weights[recorded])
        self.assertEqual(7.0, weights[imported])
        self.assertNotIn(bare, weights)

    def test_the_job_table_date_filter_includes_midnight_too(self):
        first = self.insert(datetime.datetime(2026, 12, 4, 0, 0, 0))
        tableQuery = {
            "from": 0,
            "to": 25,
            "sortColumn": "printStartDateTime",
            "sortOrder": "asc",
            "filterName": "all",
            "startDate": "04.12.2026",
            "endDate": "04.12.2026",
        }
        jobs = self.databaseManager.loadPrintJobsByQuery(tableQuery)
        self.assertEqual([first], [j.databaseId for j in jobs])


class FakeDatabaseManager:
    def __init__(self, jobs=(), weights=None):
        self.jobs = list(jobs)
        self.weights = weights or {}
        self.calls = []

    def loadCalendarJobs(self, startDay, endDay, instanceName):
        self.calls.append((startDay, endDay, instanceName))
        return self.jobs, self.weights

    def loadSelectedPrintJobs(self, databaseIds):
        return [j for j in self.jobs if str(j.databaseId) == databaseIds]


class TestPrintCalendarRoutes(unittest.TestCase):
    def setUp(self):
        self.app = flask.Flask(__name__)
        self.api = PrintJobHistoryExtendedAPI()
        self.api._canViewHistory = lambda: True
        self.api._file_manager = None
        self.api._databaseManager = FakeDatabaseManager(
            [
                job(1, datetime.datetime(2026, 12, 4, 8, 30)),
                job(2, datetime.datetime(2026, 12, 4, 19, 2), "canceled"),
            ],
            {1: 96.0},
        )

    def calendar(self, query):
        with self.app.test_request_context("/loadPrintCalendar?" + query):
            response = self.api.get_printCalendar.__wrapped__(self.api)
        return response

    def test_the_month_view_gets_jobs_days_and_totals(self):
        response = self.calendar("startDay=2026-11-30&endDay=2027-01-03&instanceName=K9")
        data = json.loads(response.get_data())
        self.assertEqual(["2026-12-04"], list(data["days"]))
        self.assertEqual(2, data["totals"]["count"])
        self.assertEqual([1, 2], [j["databaseId"] for j in data["jobs"]])
        self.assertEqual(96.0, data["jobs"][0]["weight"])
        self.assertIsNone(data["jobs"][1]["weight"])
        self.assertEqual(
            (datetime.date(2026, 11, 30), datetime.date(2027, 1, 3), "K9"),
            self.api._databaseManager.calls[0],
        )

    def test_the_year_view_gets_the_days_without_jobs(self):
        data = json.loads(
            self.calendar("mode=days&startDay=2026-01-01&endDay=2026-12-31").get_data()
        )
        self.assertNotIn("jobs", data)
        self.assertEqual(1, data["days"]["2026-12-04"]["canceled"])
        self.assertEqual("all", self.api._databaseManager.calls[0][2])

    def test_bad_requests_are_refused(self):
        for query in (
            "",
            "startDay=2026-12-01",
            "startDay=01.12.2026&endDay=31.12.2026",
            "startDay=2026-12-31&endDay=2026-12-01",
            "startDay=2026-01-01&endDay=2026-12-31",
            "mode=days&startDay=2026-01-01&endDay=2027-01-02",
            "mode=week&startDay=2026-12-01&endDay=2026-12-07",
        ):
            result = self.calendar(query)
            self.assertEqual(400, result[1], query)
        self.assertEqual([], self.api._databaseManager.calls)

    def test_reading_needs_the_view_permission(self):
        self.api._canViewHistory = lambda: False
        self.assertEqual(403, self.calendar("startDay=2026-12-01&endDay=2026-12-31")[1])
        with self.app.test_request_context("/loadPrintJob/1"):
            self.assertEqual(403, self.api.get_printJob.__wrapped__(self.api, 1)[1])

    def test_a_missing_job_is_not_found(self):
        with self.app.test_request_context("/loadPrintJob/99"):
            result = self.api.get_printJob.__wrapped__(self.api, 99)
        self.assertEqual(404, result[1])


if __name__ == "__main__":
    unittest.main()
