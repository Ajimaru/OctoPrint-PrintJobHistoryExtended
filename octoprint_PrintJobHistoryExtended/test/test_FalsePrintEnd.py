"""
Tests for an end reported before the printer printed.

A connector may report the end of the print before as the end of a new one, and the start
of that one again after it. How long that takes depends on the connection to the printer.
"""

import datetime
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.dirname(__file__))

from test_PrintJobEnd import PRINT_START, createPlugin
from test_PrintJobImage import FakeSettings
from test_SpoolManagerUsage import DatabaseTestCase, FakeDatabaseManager

from octoprint_PrintJobHistoryExtended import (
    RESTART_AFTER_CANCEL_IN_SECONDS,
    SECOND_START_IN_SECONDS,
)
from octoprint_PrintJobHistoryExtended.CameraManager import CameraManager
from octoprint_PrintJobHistoryExtended.common.SettingsKeys import SettingsKeys
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel

NAME = "bracket.gcode.3mf"
PATH = "model/" + NAME
SETTINGS = {
    SettingsKeys.SETTINGS_KEY_CAPTURE_PRINTJOBHISTORY_MODE: (
        SettingsKeys.KEY_CAPTURE_PRINTJOBHISTORY_MODE_ALWAYS
    ),
    SettingsKeys.SETTINGS_KEY_MINIMUM_PRINT_DURATION_IN_SECONDS: 30,
    SettingsKeys.SETTINGS_KEY_SHOW_PRINTJOB_DIALOG_AFTER_PRINT: True,
}


class StoringDatabaseManager(FakeDatabaseManager):
    def insertPrintJob(self, printJobModel, patience=0):
        printJobModel.save()
        return printJobModel.get_id()

    def updatePrintJob(self, printJobModel):
        printJobModel.save()
        return True

    def deletePrintJob(self, databaseId):
        PrintJobModel.delete_by_id(databaseId)
        return True

    def releaseThreadConnection(self):
        pass


class PendingDialog:
    def __init__(self):
        self.databaseId = None

    def get(self):
        return self.databaseId

    def set(self, databaseId):
        self.databaseId = databaseId

    def clear(self):
        self.databaseId = None


class FalsePrintEndTestCase(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.now = 0.0
        dateTime = SimpleNamespace(
            datetime=SimpleNamespace(
                now=lambda: PRINT_START + datetime.timedelta(seconds=self.now)
            )
        )
        for name, replacement in (
            ("datetime", dateTime),
            ("time.monotonic", lambda: self.now),
        ):
            patcher = mock.patch("octoprint_PrintJobHistoryExtended." + name, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)

        plugin = createPlugin()
        plugin._databaseManager = StoringDatabaseManager()
        plugin._settings = FakeSettings(SETTINGS)
        plugin._pendingDialogStore = PendingDialog()
        plugin._resetableFileLogHandler = mock.Mock()
        plugin._resetableFileLogHandler.readLogContent.return_value = ""
        for step in (
            "_readAndAssignCurrentTemperatureDelayed",
            "_rememberFileDataAtStartAsync",
            "_assignSlicerSettings",
            "_grabImage",
            "_createAndAssignFilamentModel",
            "_addCostsToPrintModel",
            "_cameraManager",
            "_file_manager",
            "_sendDataToClient",
        ):
            setattr(plugin, step, mock.Mock())
        plugin._isFilamentUsageStillExpected = lambda: False
        self.plugin = plugin

    def send(self, event, secondsLater=0, path=PATH, origin="printer"):
        self.now += secondsLater
        name = path.rsplit("/", 1)[-1]
        payload = {"origin": origin, "path": path, "name": name, "size": 7}
        self.plugin.on_event(event, payload)

    def state(self, *states):
        for state in states:
            self.plugin.on_event("PrinterStateChanged", {"state_id": state})

    def start(self, before="OPERATIONAL", **file):
        self.state(before)
        self.send("PrintStarted", **file)
        self.state("STARTING")

    def cancel(self, secondsLater, **file):
        self.send("PrintCancelled", secondsLater, **file)
        self.send("PrintFailed", **file)
        self.state("OPERATIONAL")

    def printToTheEnd(self, **file):
        self.start(**file)
        self.now += 300
        self.state("PRINTING")
        self.send("PrintDone", 3600, **file)
        self.state("OPERATIONAL")

    def jobs(self):
        return [job.printStatusResult for job in PrintJobModel.select()]

    def actions(self):
        calls = self.plugin._sendDataToClient.call_args_list
        return [call.args[0]["action"] for call in calls]

    def test_aPrintIsNotDoneBeforeItPrinted(self):
        for wait in (20, 45, 70, SECOND_START_IN_SECONDS - 1):
            with self.subTest(wait=wait):
                PrintJobModel.delete().execute()
                self.start()
                self.send("PrintDone", wait)
                self.assertEqual(self.jobs(), [])

                self.now += 1
                self.printToTheEnd(path=NAME)
                self.assertEqual(self.jobs(), ["success"])

    def test_aCancelThatWasNoneIsTakenBack(self):
        for second in (PATH, NAME):
            with self.subTest(second=second):
                PrintJobModel.delete().execute()
                self.plugin._sendDataToClient.reset_mock()
                self.start()
                started = PRINT_START + datetime.timedelta(seconds=self.now)
                self.cancel(45)
                self.assertEqual(self.jobs(), ["canceled"])
                canceledId = PrintJobModel.get().get_id()
                self.assertEqual(self.plugin._pendingDialogStore.get(), canceledId)

                self.now += 1
                self.start(path=second)
                self.assertEqual(self.jobs(), [])
                self.assertIsNone(self.plugin._pendingDialogStore.get())
                self.plugin._sendDataToClient.assert_called_with(
                    {"action": "printJobRemoved", "databaseId": canceledId}
                )
                self.plugin._cameraManager.deleteSnapshot.assert_called_with(
                    CameraManager.buildSnapshotFilename(started)
                )

                self.state("PRINTING")
                self.send("PrintDone", 3600, path=second)
                self.assertEqual(self.jobs(), ["success"])

    def test_aRealCancelStays(self):
        # while the printer prepares, and what is started after that
        for name, file, wait, nextFile in (
            ("nothing", {}, 0, None),
            ("the same later", {}, RESTART_AFTER_CANCEL_IN_SECONDS + 1, {}),
            ("another file", {}, 1, {"path": "cube.gcode.3mf"}),
            ("a local file", {"origin": "local"}, 1, {"origin": "local"}),
            ("a local file of that name", {}, 1, {"origin": "local"}),
        ):
            with self.subTest(name):
                PrintJobModel.delete().execute()
                self.start(**file)
                self.cancel(45, **file)
                self.now += wait
                if nextFile is not None:
                    self.start(**nextFile)
                self.assertEqual(self.jobs(), ["canceled"])
                self.assertNotIn("printJobRemoved", self.actions())
                self.now += 1000

    def test_aLostConnectionStays(self):
        self.start()
        self.send("PrintFailed", 45)
        self.start(before="CONNECTING")

        self.assertEqual(self.jobs(), ["failed"])

    def test_onlyTheLastCancelIsTakenBack(self):
        self.start()
        self.cancel(45)
        self.start(path="cube.gcode.3mf")
        self.start()

        self.assertEqual(self.jobs(), ["canceled"])

    def test_aCancelWhilePrintingStays(self):
        self.start()
        self.state("PRINTING")
        self.cancel(45)
        self.start()

        self.assertEqual(self.jobs(), ["canceled"])

    def test_aCancelAfterAPauseStays(self):
        # the resumed print is reported as started again and has not printed since
        self.start()
        self.state("PRINTING", "PAUSED")
        self.send("PrintStarted", 60)
        self.state("STARTING")
        self.cancel(10)
        self.start()

        self.assertEqual(self.jobs(), ["canceled"])

    def test_aPrintThatMayHavePrintedIsStored(self):
        for name, before, wait in (
            # the connection came back while the print was running
            ("reconnected", "CONNECTING", 45),
            # a serial or Klipper printer changes its state before it reports the start
            ("other connectors", "STARTING", 45),
            # a connector that never says that the printer prints
            ("state never told", "OPERATIONAL", SECOND_START_IN_SECONDS),
        ):
            for event, status in (
                ("PrintDone", "success"),
                ("PrintCancelled", "canceled"),
            ):
                with self.subTest(name, event=event):
                    PrintJobModel.delete().execute()
                    self.start(before=before)
                    self.send(event, wait)
                    self.start()
                    self.assertEqual(self.jobs(), [status])
                    self.now += 1000

    def test_anImageStillInTheMakingGoesWithItsJob(self):
        self.plugin._takePreviewImage = lambda *arguments: True
        self.start()
        snapshot = CameraManager.buildSnapshotFilename(
            self.plugin._currentPrintJobModel.printStartDateTime
        )
        self.cancel(45)
        self.start()
        self.plugin._cameraManager.deleteSnapshot.reset_mock()
        self.plugin._sendDataToClient.reset_mock()

        self.plugin._grabImageInBackground("thumbnail", snapshot, "printer", PATH)
        self.plugin._cameraManager.deleteSnapshot.assert_called_once_with(snapshot)
        self.assertEqual(self.actions(), [])

        self.plugin._grabImageInBackground("thumbnail", "another", "printer", PATH)
        self.plugin._cameraManager.deleteSnapshot.assert_called_once()
        self.assertEqual(self.actions(), ["printJobImageUpdated"])

    def test_aJobThatCouldNotBeRemovedKeepsItsImage(self):
        self.plugin._databaseManager.deletePrintJob = mock.Mock(return_value=False)
        self.start()
        self.cancel(45)
        self.plugin._cameraManager.deleteSnapshot.reset_mock()
        self.plugin._sendDataToClient.reset_mock()
        self.start()

        self.plugin._databaseManager.deletePrintJob.assert_called_once()
        self.plugin._cameraManager.deleteSnapshot.assert_not_called()
        self.assertIsNone(self.plugin._removedSnapshot)
        self.assertNotIn("printJobRemoved", self.actions())
        self.printToTheEnd()
        self.assertEqual(self.jobs(), ["canceled", "success"])

    def test_aFailingRemovalDoesNotStopThePrintThatGoesOn(self):
        self.plugin._databaseManager.deletePrintJob = mock.Mock(side_effect=OSError)
        self.start()
        self.cancel(45)
        self.printToTheEnd()

        self.assertEqual(self.jobs(), ["canceled", "success"])


del DatabaseTestCase

if __name__ == "__main__":
    unittest.main()
