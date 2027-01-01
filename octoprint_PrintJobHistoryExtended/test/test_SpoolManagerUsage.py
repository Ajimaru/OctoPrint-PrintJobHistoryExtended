"""
Tests for taking the filament usage and the tool mapping over from SpoolManagerExtended.

The plugin class cannot be instantiated without a running OctoPrint, so the methods are
exercised on an instance created without __init__ that provides only what they touch.
"""

import datetime
import logging
import os
import sys
import threading
import unittest
from concurrent.futures import Future
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from peewee import SqliteDatabase

from octoprint_PrintJobHistoryExtended import PrintJobHistoryExtendedPlugin
from octoprint_PrintJobHistoryExtended.common.SettingsKeys import SettingsKeys
from octoprint_PrintJobHistoryExtended.DatabaseManager import MODELS
from octoprint_PrintJobHistoryExtended.models.FilamentModel import FilamentModel
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel

PRINT_START = datetime.datetime(2026, 9, 24, 19, 5, 0)


class FakeSettings:
    def __init__(self, values=None):
        self._values = dict(values or {})

    def get(self, path):
        return self._values.get(path[0])


class FakeDatabaseManager:
    def __init__(self):
        self.updatedPrintJobs = []
        self.isStoring = True

    def loadPrintJob(self, databaseId):
        return PrintJobModel.get_by_id(databaseId)

    def updatePrintJob(self, printJobModel):
        self.updatedPrintJobs.append(printJobModel)
        for filamentModel in printJobModel.getFilamentModels():
            filamentModel.printJob = printJobModel
            filamentModel.save()
        return self.isStoring


def createPlugin(spoolManager=None):
    plugin = PrintJobHistoryExtendedPlugin.__new__(PrintJobHistoryExtendedPlugin)
    plugin._logger = logging.getLogger("test")
    plugin._settings = FakeSettings({SettingsKeys.SETTINGS_KEY_DEFAULT_TOOL_ID: "tool0"})
    plugin._spoolManagerPluginImplementation = spoolManager
    plugin._spoolManagerPluginImplementationState = (
        "enabled" if spoolManager != None else None
    )
    plugin._databaseManager = FakeDatabaseManager()
    plugin._backfillLock = threading.Lock()
    plugin._backfillTargetDatabaseId = None
    plugin._backfillTargetPrintEndDateTime = None
    plugin._file_manager = None
    plugin._sendDataToClient = mock.Mock()
    plugin._recalculateCostsInPlace = mock.Mock()
    return plugin


class DatabaseTestCase(unittest.TestCase):
    def setUp(self):
        self.database = SqliteDatabase(":memory:")
        self.database.bind(MODELS)
        self.database.connect()
        self.database.create_tables(MODELS)

        patcher = mock.patch(
            "octoprint_PrintJobHistoryExtended.TransformPrintJob2JSON.transformPrintJobModel",  # noqa: E501
            return_value={},
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.database.close()

    def createStoredPrintJob(self):
        printJob = PrintJobModel()
        printJob.fileOrigin = "printer"
        printJob.fileName = "cover.gcode"
        printJob.filePathName = "cover.gcode"
        printJob.printStartDateTime = PRINT_START
        printJob.printEndDateTime = PRINT_START + datetime.timedelta(hours=4)
        printJob.save()
        for toolId in ["total", "tool3"]:
            filament = FilamentModel()
            filament.toolId = toolId
            filament.printJob = printJob
            filament.calculatedLength = 42117.06
            filament.save()
        return printJob

    def waitFor(self, plugin, printJob):
        plugin._backfillTargetDatabaseId = printJob.get_id()
        plugin._backfillTargetPrintEndDateTime = datetime.datetime.now()


def usageReport(tools, job=None, printStatus="success"):
    return {
        "apiVersion": 1,
        "capturedAt": "2026-09-24T23:37:42.401000",
        "printStatus": printStatus,
        "source": "moonraker",
        "tools": tools,
        "job": job
        if job != None
        else {
            "origin": "printer",
            "path": "cover.gcode",
            "name": "cover.gcode",
            "printStartDateTime": (
                PRINT_START + datetime.timedelta(seconds=1)
            ).isoformat(),
        },
    }


TOOL3_USAGE = {
    "toolIndex": 3,
    "usedLength": 5737.0,
    "usedWeight": 14.5,
    "usedCost": 0.21,
    "source": "moonraker",
}


class PrintJobUsageReportTestCase(DatabaseTestCase):
    def test_reportFillsTheWaitingJob(self):
        plugin = createPlugin()
        printJob = self.createStoredPrintJob()
        self.waitFor(plugin, printJob)

        plugin._onPrintJobUsageBookedByPeer(
            usageReport([None, None, None, TOOL3_USAGE], printStatus="canceled")
        )

        stored = PrintJobModel.get_by_id(printJob.get_id())
        self.assertEqual(stored.getFilamentModelByToolId("tool3").usedLength, 5737.0)
        self.assertEqual(stored.getFilamentModelByToolId("total").usedLength, 5737.0)
        self.assertEqual(stored.getFilamentModelByToolId("tool0"), None)
        self.assertEqual(len(plugin._databaseManager.updatedPrintJobs), 1)

    def test_usageThatWasNotStoredIsNotAnnounced(self):
        plugin = createPlugin()
        plugin._databaseManager.isStoring = False
        self.waitFor(plugin, self.createStoredPrintJob())

        plugin._onPrintJobUsageBookedByPeer(usageReport([None, None, None, TOOL3_USAGE]))

        plugin._sendDataToClient.assert_not_called()

    def test_reportForAnotherFileIsIgnored(self):
        plugin = createPlugin()
        printJob = self.createStoredPrintJob()
        self.waitFor(plugin, printJob)

        job = {
            "origin": "printer",
            "path": "other.gcode",
            "name": "other.gcode",
            "printStartDateTime": None,
        }
        plugin._onPrintJobUsageBookedByPeer(
            usageReport([None, None, None, TOOL3_USAGE], job=job)
        )

        self.assertEqual(plugin._databaseManager.updatedPrintJobs, [])

    def test_reportForAnotherPrintOfTheSameFileIsIgnored(self):
        plugin = createPlugin()
        printJob = self.createStoredPrintJob()
        self.waitFor(plugin, printJob)

        job = {
            "origin": "printer",
            "path": "cover.gcode",
            "name": "cover.gcode",
            "printStartDateTime": (PRINT_START - datetime.timedelta(hours=5)).isoformat(),
        }
        plugin._onPrintJobUsageBookedByPeer(
            usageReport([None, None, None, TOOL3_USAGE], job=job)
        )

        self.assertEqual(plugin._databaseManager.updatedPrintJobs, [])

    def test_reportWithoutAKnownFileIsTaken(self):
        # a print started at the Bambu printer, reported by a peer that only saw its start
        plugin = createPlugin()
        printJob = self.createStoredPrintJob()
        self.waitFor(plugin, printJob)
        job = {"origin": "printer", "path": "???", "printStartDateTime": None}
        plugin._onPrintJobUsageBookedByPeer(
            usageReport([None, None, None, TOOL3_USAGE], job=job)
        )

        self.assertEqual(len(plugin._databaseManager.updatedPrintJobs), 1)

    def test_reportWithAStartWithinThePrintIsTaken(self):
        # A peer that took the resume of a paused print for its start, seen on an A1 mini.
        for startedAfter, isTaken in ((117, True), (4 * 3600 + 120, False)):
            with self.subTest(startedAfter=startedAfter):
                plugin = createPlugin()
                printJob = self.createStoredPrintJob()
                self.waitFor(plugin, printJob)
                start = PRINT_START + datetime.timedelta(seconds=startedAfter)
                job = {
                    "origin": "printer",
                    "path": "cover.gcode",
                    "name": "cover.gcode",
                    "printStartDateTime": start.isoformat(),
                }
                plugin._onPrintJobUsageBookedByPeer(
                    usageReport([None, None, None, TOOL3_USAGE], job=job)
                )

                updated = len(plugin._databaseManager.updatedPrintJobs)
                self.assertEqual(updated, 1 if isTaken else 0)

    def test_emptyReportChangesNothing(self):
        plugin = createPlugin()
        printJob = self.createStoredPrintJob()
        self.waitFor(plugin, printJob)

        plugin._onPrintJobUsageBookedByPeer(
            usageReport([None, None, None, None], printStatus="canceled")
        )

        self.assertEqual(plugin._databaseManager.updatedPrintJobs, [])

    def test_reportWithoutWaitingJobIsIgnored(self):
        plugin = createPlugin()
        self.createStoredPrintJob()

        plugin._onPrintJobUsageBookedByPeer(usageReport([None, None, None, TOOL3_USAGE]))

        self.assertEqual(plugin._databaseManager.updatedPrintJobs, [])

    def test_perToolEventAndReportConverge(self):
        plugin = createPlugin()
        printJob = self.createStoredPrintJob()
        self.waitFor(plugin, printJob)

        perToolEvent = {
            "toolId": 3,
            "usedLength": 5737.0,
            "usedWeight": 14.5,
            "usedCost": 0.21,
            "source": "moonraker",
            "printStatus": "canceled",
        }
        plugin._onSpoolUsageBookedByPeer(perToolEvent)
        plugin._onPrintJobUsageBookedByPeer(
            usageReport([None, None, None, TOOL3_USAGE], printStatus="canceled")
        )

        stored = PrintJobModel.get_by_id(printJob.get_id())
        self.assertEqual(stored.getFilamentModelByToolId("tool3").usedLength, 5737.0)
        self.assertEqual(stored.getFilamentModelByToolId("total").usedLength, 5737.0)

    def test_reportFillsAJobStoredWithoutFilament(self):
        plugin = createPlugin()
        printJob = PrintJobModel()
        printJob.fileOrigin = "local"
        printJob.fileName = "Rocket.gcode"
        printJob.filePathName = "Rocket.gcode"
        printJob.printStartDateTime = PRINT_START
        printJob.save()
        self.waitFor(plugin, printJob)

        toolUsage = {
            "toolIndex": 0,
            "databaseId": 31,
            "spoolName": "Orange",
            "vendor": "Kingroon",
            "material": "PLA",
            "diameter": 1.75,
            "density": 1.23,
            "usedLength": 653.24,
            "usedWeight": 1.93,
            "usedCost": 0.0155,
            "source": "odometer",
        }
        job = {
            "origin": "local",
            "path": "Rocket.gcode",
            "name": "Rocket.gcode",
            "printStartDateTime": PRINT_START.isoformat(),
        }
        plugin._onPrintJobUsageBookedByPeer(
            usageReport([toolUsage], job=job, printStatus="failed")
        )

        stored = PrintJobModel.get_by_id(printJob.get_id())
        tool0 = stored.getFilamentModelByToolId("tool0")
        self.assertEqual(
            (tool0.usedLength, tool0.spoolName, tool0.vendor, tool0.density),
            (653.24, "Orange", "Kingroon", 1.23),
        )
        total = stored.getFilamentModelByToolId("total")
        self.assertEqual(
            (total.usedLength, total.usedWeight, total.spoolName, total.material),
            (653.24, 1.93, "Orange", "PLA"),
        )

    def test_spoolChangedDuringTheJobNamesAllSpools(self):
        plugin = createPlugin()
        printJob = self.createStoredPrintJob()
        self.waitFor(plugin, printJob)

        toolUsage = dict(
            TOOL3_USAGE,
            spoolName="Black",
            vendor="Sunlu",
            material="PETG",
            spools=[
                {
                    "databaseId": 31,
                    "spoolName": "Orange",
                    "vendor": "Kingroon",
                    "material": "PLA",
                    "usedLength": 2000.0,
                },
                {
                    "databaseId": 32,
                    "spoolName": "Black",
                    "vendor": "Sunlu",
                    "material": "PETG",
                    "usedLength": 3737.0,
                },
            ],
        )
        plugin._onPrintJobUsageBookedByPeer(usageReport([None, None, None, toolUsage]))

        stored = PrintJobModel.get_by_id(printJob.get_id())
        tool3 = stored.getFilamentModelByToolId("tool3")
        self.assertEqual(
            (tool3.usedLength, tool3.spoolName, tool3.vendor),
            (5737.0, "Orange, Black", "Kingroon, Sunlu"),
        )
        self.assertEqual(stored.getFilamentModelByToolId("total").material, "PLA, PETG")

    def test_singleSpoolKeepsTheCapturedSpool(self):
        plugin = createPlugin()
        printJob = self.createStoredPrintJob()
        tool3 = printJob.getFilamentModelByToolId("tool3")
        tool3.spoolName = "Captured"
        tool3.save()
        self.waitFor(plugin, printJob)

        toolUsage = dict(
            TOOL3_USAGE,
            spoolName="Reported",
            spools=[{"databaseId": 31, "spoolName": "Reported", "usedLength": 5737.0}],
        )
        plugin._onPrintJobUsageBookedByPeer(usageReport([None, None, None, toolUsage]))

        stored = PrintJobModel.get_by_id(printJob.get_id())
        self.assertEqual(stored.getFilamentModelByToolId("tool3").spoolName, "Captured")

    def test_perToolEventIsIgnoredWhenThePeerReportsWholeJobs(self):
        # After a pause the per-tool event only carries the part since the pause; the
        # report that follows carries the whole job and must not be replaced by it
        spoolManager = mock.Mock(
            spec=["api_getJobFilamentUsage", "api_getLastPrintJobUsage"]
        )
        plugin = createPlugin(spoolManager)
        printJob = self.createStoredPrintJob()
        self.waitFor(plugin, printJob)

        perToolEvent = {
            "toolId": 3,
            "usedLength": 1200.0,
            "usedWeight": 3.0,
            "usedCost": 0.05,
            "source": "odometer",
            "printStatus": "success",
        }
        plugin._onPrintJobUsageBookedByPeer(usageReport([None, None, None, TOOL3_USAGE]))
        plugin._onSpoolUsageBookedByPeer(perToolEvent)

        stored = PrintJobModel.get_by_id(printJob.get_id())
        self.assertEqual(stored.getFilamentModelByToolId("tool3").usedLength, 5737.0)
        self.assertEqual(len(plugin._databaseManager.updatedPrintJobs), 1)

    def test_perToolEventStillFillsTheJobForAnOlderPeer(self):
        spoolManager = mock.Mock(spec=["api_getLastPrintJobUsage"])
        plugin = createPlugin(spoolManager)
        printJob = self.createStoredPrintJob()
        self.waitFor(plugin, printJob)

        plugin._onSpoolUsageBookedByPeer(
            {
                "toolId": 3,
                "usedLength": 5737.0,
                "usedWeight": 14.5,
                "usedCost": 0.21,
                "source": "odometer",
                "printStatus": "success",
            }
        )

        stored = PrintJobModel.get_by_id(printJob.get_id())
        self.assertEqual(stored.getFilamentModelByToolId("tool3").usedLength, 5737.0)


class JobFilamentUsageTestCase(unittest.TestCase):
    def test_usesThePhysicalToolsFromSpoolManager(self):
        spoolManager = mock.Mock()
        spoolManager.api_getJobFilamentUsage.return_value = {
            "tool3": {"length": 42117.06, "volume": 101.3}
        }
        plugin = createPlugin(spoolManager)

        usage = plugin._readJobFilamentUsageFromPeer("printer", "cover.gcode")

        self.assertEqual(usage, {"tool3": {"length": 42117.06, "volume": 101.3}})
        spoolManager.api_getJobFilamentUsage.assert_called_once_with(
            "printer", "cover.gcode"
        )

    def test_olderSpoolManagerFallsBack(self):
        spoolManager = mock.Mock(spec=["api_getSelectedSpoolInformations"])
        plugin = createPlugin(spoolManager)
        self.assertEqual(
            plugin._readJobFilamentUsageFromPeer("printer", "cover.gcode"), None
        )

    def test_unknownJobFallsBack(self):
        spoolManager = mock.Mock()
        spoolManager.api_getJobFilamentUsage.return_value = None
        plugin = createPlugin(spoolManager)
        self.assertEqual(
            plugin._readJobFilamentUsageFromPeer("printer", "cover.gcode"), None
        )

    def test_failingSpoolManagerFallsBack(self):
        spoolManager = mock.Mock()
        spoolManager.api_getJobFilamentUsage.side_effect = RuntimeError("boom")
        plugin = createPlugin(spoolManager)
        self.assertEqual(
            plugin._readJobFilamentUsageFromPeer("printer", "cover.gcode"), None
        )

    def test_withoutSpoolManager(self):
        plugin = createPlugin()
        self.assertEqual(
            plugin._readJobFilamentUsageFromPeer("printer", "cover.gcode"), None
        )


class TemperatureTestCase(unittest.TestCase):
    def createJob(self, calculatedLengthByTool):
        printJob = PrintJobModel()
        printJob.filamentModelsByToolId = {}
        for toolId, calculatedLength in calculatedLengthByTool.items():
            filament = FilamentModel()
            filament.toolId = toolId
            filament.calculatedLength = calculatedLength
            printJob.addFilamentModel(filament)
        return printJob

    def storedTemperatures(self, printJob):
        return [(t.sensorName, t.sensorValue) for t in printJob.getTemperatureModels()]

    def printTemperatures(self, plugin, *samples):
        samplesBySensor = {}
        for currentTemps in samples:
            plugin._collectTemperatureSample(samplesBySensor, currentTemps)
        return plugin._resolvePrintTemperatures(samplesBySensor)

    def test_collectsEveryReportedTool(self):
        plugin = createPlugin()
        result = self.printTemperatures(
            plugin,
            {
                "bed": {"target": 60.0},
                "tool0": {"target": 0, "actual": 54.0},
                "chamber": {"target": 40.0},
            },
            {
                "bed": {"target": 60.0},
                "tool0": {"target": 0, "actual": 49.0},
                "tool1": {"target": 250.0},
            },
        )
        self.assertEqual(result, {"bed": 60.0, "tool0": 54.0, "tool1": 250.0})

    def test_heaterTheConnectorHasNoNameForIsSkipped(self):
        # the Moonraker connector reports "heater_generic panda_breath" under None; it
        # used to fail the whole sample, bed and nozzle included
        plugin = createPlugin()
        result = self.printTemperatures(
            plugin,
            {
                "bed": {"target": 60.0},
                None: {"target": 45.0},
                "tool0": {"target": 0, "actual": 32.0},
            },
        )
        self.assertEqual(result, {"bed": 60.0, "tool0": 32.0})

    def test_purgeBeforeThePrintIsNotThePrintTemperature(self):
        # A1 mini, 2026-10-06: calibration at 140, filament purge at 250, PLA printed at
        # 220, cool-down with the heaters off. It was stored as 250.
        plugin = createPlugin()
        samples = (
            [{"bed": {"target": 65.0}, "tool0": {"target": 140.0}}] * 3
            + [{"bed": {"target": 65.0}, "tool0": {"target": 250.0}}] * 4
            + [{"bed": {"target": 65.0}, "tool0": {"target": 220.0}}] * 40
            + [
                {
                    "bed": {"target": 0, "actual": 60.0},
                    "tool0": {"target": 0, "actual": 180.0},
                }
            ]
            * 2
        )
        self.assertEqual(
            self.printTemperatures(plugin, *samples), {"bed": 65.0, "tool0": 220.0}
        )

    def test_firstLayerTemperatureDoesNotWin(self):
        plugin = createPlugin()
        samples = [{"tool0": {"target": 220.0}}] * 8 + [{"tool0": {"target": 215.0}}] * 60
        self.assertEqual(self.printTemperatures(plugin, *samples), {"tool0": 215.0})

    def test_onATieTheLaterTargetWins(self):
        # a print stopped right after the purge: one sample each
        plugin = createPlugin()
        result = self.printTemperatures(
            plugin, {"tool0": {"target": 250.0}}, {"tool0": {"target": 220.0}}
        )
        self.assertEqual(result, {"tool0": 220.0})

    def trackedTemperatures(self, *samples):
        # samples: what the printer reports every 15 seconds, (position in the file,
        # target of tool0)
        plugin = createPlugin()
        printJob = PrintJobModel()
        plugin._currentPrintJobModel = printJob
        remaining = list(samples)
        printer = mock.Mock()
        printer.is_paused.return_value = False
        printer.is_printing.side_effect = lambda: len(remaining) > 1

        def currentData():
            return {"progress": {"filepos": remaining[0][0], "completion": None}}

        def nextSample(seconds):
            if seconds == 15:
                remaining.pop(0)

        printer.get_current_data.side_effect = currentData
        printer.get_current_temperatures.side_effect = lambda: {
            "tool0": {"target": remaining[0][1]}
        }
        with mock.patch(
            "octoprint_PrintJobHistoryExtended.time.sleep", side_effect=nextSample
        ):
            plugin._trackPrintTemperaturesAsync(printer, printJob, 60, 15)
        return printJob.printTemperatures

    def test_waitingForTheChamberDoesNotCount(self):
        # a tool changer, 2026-12-31: the head waited at 170 for 18 minutes until the
        # chamber was warm, then printed at 260 for 9 minutes. That made it 170.
        samples = [(20000, 140.0), (21000, 210.0)] + [(22000, 170.0)] * 74
        samples += [(23000 + 20000 * index, 260.0) for index in range(36)]
        self.assertEqual(self.trackedTemperatures(*samples), {"tool0": 260.0})

    def test_aPauseDoesNotCount(self):
        samples = [(1000 * index, 220.0) for index in range(10)]
        samples += [(9000, 150.0)] * 40
        samples += [(1000 * index, 220.0) for index in range(10, 14)]
        self.assertEqual(self.trackedTemperatures(*samples), {"tool0": 220.0})

    def test_aPrinterThatReportsNoProgress(self):
        samples = [(None, 250.0)] * 2 + [(None, 220.0)] * 5
        self.assertEqual(self.trackedTemperatures(*samples), {"tool0": 220.0})

    def test_aPrinterWhoseProgressCannotBeRead(self):
        plugin = createPlugin()
        printJob = PrintJobModel()
        plugin._currentPrintJobModel = printJob
        printer = mock.Mock()
        printer.is_paused.return_value = False
        printer.is_printing.return_value = False
        printer.get_current_data.side_effect = RuntimeError("boom")
        printer.get_current_temperatures.return_value = {"tool0": {"target": 220.0}}
        with mock.patch("octoprint_PrintJobHistoryExtended.time.sleep"):
            plugin._trackPrintTemperaturesAsync(printer, printJob, 60, 15)
        self.assertEqual(printJob.printTemperatures, {"tool0": 220.0})

    def trackedOnAToolChanger(self, *samples):
        # samples: what a Klipper printer reports every 15 seconds, (active extruder,
        # targets of tool0 and tool1); the print moves on in between
        plugin = createPlugin()
        printJob = PrintJobModel()
        plugin._currentPrintJobModel = printJob
        remaining = list(samples)
        printer = mock.Mock()
        printer.is_paused.return_value = False
        printer.is_printing.side_effect = lambda: len(remaining) > 1
        printer.get_current_data.side_effect = lambda: {
            "progress": {"filepos": -len(remaining), "completion": None}
        }
        printer.get_current_temperatures.side_effect = lambda: {
            "bed": {"target": 55.0},
            "tool0": {"target": remaining[0][1]},
            "tool1": {"target": remaining[0][2]},
        }
        printer.current_connection.connector = "moonraker"

        def call(method, params):
            self.assertEqual(method, "printer.objects.query")
            self.assertIn("toolhead", params["objects"])
            answer = Future()
            if remaining[0][0] == None:
                answer.set_exception(RuntimeError("no answer"))
            else:
                answer.set_result({"status": {"toolhead": {"extruder": remaining[0][0]}}})
            return answer

        printer.current_connection._client.call_method.side_effect = call

        def nextSample(seconds):
            if seconds == 15:
                remaining.pop(0)

        with mock.patch(
            "octoprint_PrintJobHistoryExtended.time.sleep", side_effect=nextSample
        ):
            plugin._trackPrintTemperaturesAsync(printer, printJob, 60, 15)
        return printJob.printTemperatures

    def test_aHeadWaitingForItsNextTurnDoesNotCount(self):
        # Snapmaker U1, 2027-01-01: a head used for a few layers waited at 70 for longer
        # than it printed at 220, and the job was stored with the 210 of another head
        samples = [("extruder", 210.0, 70.0)] * 60 + [("extruder1", 55.0, 220.0)] * 20
        self.assertEqual(
            self.trackedOnAToolChanger(*samples),
            {"bed": 55.0, "tool0": 210.0, "tool1": 220.0},
        )

    def test_thePauseIsReadWithTheSameQuery(self):
        plugin = createPlugin()
        printJob = PrintJobModel()
        plugin._currentPrintJobModel = printJob
        printer = mock.Mock()
        printer.is_paused.return_value = False
        printer.is_printing.side_effect = [True, False]
        printer.get_current_data.return_value = {}
        printer.get_current_temperatures.return_value = {}
        printer.current_connection.connector = "moonraker"
        answers = [Future(), Future()]
        for answer, total in zip(answers, (300.0, 330.0)):
            answer.set_result(
                {
                    "status": {
                        "print_stats": {
                            "total_duration": total,
                            "print_duration": 100.0,
                            "filament_used": 500.0,
                        }
                    }
                }
            )
        call = printer.current_connection._client.call_method
        call.side_effect = answers
        with mock.patch("octoprint_PrintJobHistoryExtended.time.sleep"):
            plugin._trackPrintTemperaturesAsync(printer, printJob, 60, 15)
        self.assertEqual(printJob.klipperPausedSeconds, 30.0)
        self.assertEqual(call.call_count, 2)

    def test_withoutTheActiveHeadEverySampleCounts(self):
        samples = [(None, 210.0, 70.0)] * 60 + [(None, 55.0, 220.0)] * 20
        self.assertEqual(
            self.trackedOnAToolChanger(*samples),
            {"bed": 55.0, "tool0": 210.0, "tool1": 70.0},
        )

    def missingTemperaturesLog(self, lastSleep):
        # What the capture logs when the print ends during the given sleep: the delay of
        # 60 seconds or the 15 seconds between two readings, none of which had a value.
        plugin = createPlugin()
        printJob = self.createJob({"total": 100.0, "tool0": 100.0})
        plugin._currentPrintJobModel = printJob
        printer = mock.Mock()
        printer.get_current_data.return_value = {}
        printer.get_current_temperatures.return_value = {}
        records = []

        def sleep(seconds):
            if seconds == lastSleep:
                with self.assertLogs(plugin._logger, "INFO") as captured:
                    plugin._assignPrintTemperatures(printJob)
                records.extend(captured.records)
                plugin._currentPrintJobModel = None

        with mock.patch(
            "octoprint_PrintJobHistoryExtended.time.sleep", side_effect=sleep
        ):
            plugin._trackPrintTemperaturesAsync(printer, printJob, 60, 15)
        self.assertEqual(self.storedTemperatures(printJob), [])
        return [(record.levelname, record.getMessage()) for record in records]

    def test_aPrintShorterThanTheDelayIsNoReasonToWarn(self):
        # A1 mini, 2026-12-30: canceled after 55 seconds, read from 60 seconds on
        self.assertEqual(
            self.missingTemperaturesLog(60),
            [("INFO", "The print ended before the first temperature reading")],
        )

    def test_aPrintWithoutAnyReadingIsReported(self):
        self.assertEqual(
            self.missingTemperaturesLog(15),
            [
                (
                    "WARNING",
                    "No temperature was tracked during this print, storing none",
                )
            ],
        )

    def test_actualOnlyCountsWithoutAnyTarget(self):
        # the overshoot while heating up must not replace the target the printer reported
        plugin = createPlugin()
        result = self.printTemperatures(
            plugin,
            {"tool0": {"target": 0, "actual": 236.0}},
            {"tool0": {"target": 220.0, "actual": 221.0}},
            {"tool1": {"actual": 48.0}},
            {"tool1": {"actual": 51.5}},
        )
        self.assertEqual(result, {"tool0": 220.0, "tool1": 51.5})

    def test_usedToolThePrinterDoesNotReportIsUnknown(self):
        # A tool changer printing on its 4th head while the connector only reports the
        # first: the parked head's 54 degrees must not be stored as the nozzle
        # temperature.
        plugin = createPlugin()
        printJob = self.createJob({"total": 42117.06, "tool3": 42117.06})

        toolIds = plugin._resolveTemperatureToolIds(printJob)
        plugin._addTemperaturesToPrintModel(
            printJob, {"bed": 90.0, "tool0": 54.0}, toolIds
        )

        self.assertEqual(
            self.storedTemperatures(printJob), [("bed", 90.0), ("tool3", None)]
        )

    def test_hottestUsedToolIsTheNozzleTemperature(self):
        plugin = createPlugin()
        printJob = self.createJob(
            {"total": 300.0, "tool0": 100.0, "tool1": 200.0, "tool2": 0.0}
        )

        toolIds = plugin._resolveTemperatureToolIds(printJob)
        plugin._addTemperaturesToPrintModel(
            printJob,
            {"bed": 60.0, "tool0": 215.0, "tool1": 245.0, "tool2": 260.0},
            toolIds,
        )

        self.assertEqual(toolIds, ["tool0", "tool1"])
        self.assertEqual(
            self.storedTemperatures(printJob), [("bed", 60.0), ("tool1", 245.0)]
        )

    def test_withoutCalculatedDataTheDefaultToolIsUsed(self):
        plugin = createPlugin()
        printJob = self.createJob({"total": None})

        toolIds = plugin._resolveTemperatureToolIds(printJob)
        plugin._addTemperaturesToPrintModel(
            printJob, {"bed": 60.0, "tool0": 215.0}, toolIds
        )

        self.assertEqual(
            self.storedTemperatures(printJob), [("bed", 60.0), ("tool0", 215.0)]
        )


if __name__ == "__main__":
    unittest.main()
