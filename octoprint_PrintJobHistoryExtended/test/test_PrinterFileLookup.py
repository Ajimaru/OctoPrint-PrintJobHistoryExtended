"""
Tests for finding a print's file on the printer, whatever the connector calls it.

A connector may name a print by its file only, without the folder it was started from, and
a print started at the printer by the job before.
"""

import datetime
import ftplib
import io
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.dirname(__file__))

from test_PrintJobEnd import (
    BAMBU_GCODE,
    createPluginForSlicerSettings,
    createStartedPrintJob,
)
from test_SpoolManagerUsage import DatabaseTestCase
from test_SpoolManagerUsage import createPlugin as createPluginWaitingForReports

from octoprint_PrintJobHistoryExtended import SECOND_START_IN_SECONDS
from octoprint_PrintJobHistoryExtended.common import PrintJobUtils
from octoprint_PrintJobHistoryExtended.common.PrinterFileSlicerSettings import (
    isRefusedByPrinter,
)

NAME = "bracket.gcode.3mf"
PATH = "model/" + NAME
OTHER = "cube.gcode.3mf"


def named(path, size=0, **more):
    return dict(
        origin="printer", path=path, name=path.rsplit("/", 1)[-1], size=size, **more
    )


def downloadError(cause):
    try:
        raise RuntimeError("There was an error downloading the file") from cause
    except RuntimeError as error:
        return error


REFUSED = ftplib.error_perm("550 ")


class SameFileTestCase(unittest.TestCase):
    def test_aPathMayLackTheFolderAndHaveASuffixMore(self):
        for one, other, expected in [
            (NAME, NAME, True),
            (NAME, PATH, True),
            ("model/part.gcode", "part.gcode.3mf", True),
            ("rack" + NAME, NAME, False),
            (PATH, "cache/" + NAME, False),
            (OTHER, PATH, False),
            ("???", "???", False),
            (None, PATH, False),
        ]:
            with self.subTest(one=one, other=other):
                self.assertEqual(PrintJobUtils.isSameFilePath(one, other), expected)
                self.assertEqual(PrintJobUtils.isSameFilePath(other, one), expected)

    def test_onlyAPrinterWithoutTheFileRefusesIt(self):
        for cause, expected in [
            (REFUSED, True),
            (ftplib.error_perm("530 Not logged in"), False),
            (ftplib.error_temp("425 Failed to open the connection"), False),
            (TimeoutError("550"), False),
        ]:
            with self.subTest(cause=cause):
                self.assertEqual(isRefusedByPrinter(downloadError(cause)), expected)


class PrintJobFileTestCase(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        clock = mock.patch(
            "octoprint_PrintJobHistoryExtended.time.monotonic", lambda: self.now
        )
        clock.start()
        self.addCleanup(clock.stop)

        self.plugin = createPluginForSlicerSettings()
        for step in (
            "_resetableFileLogHandler",
            "_readAndAssignCurrentTemperatureDelayed",
            "_rememberFileDataAtStartAsync",
            "_capturePrintJobData",
        ):
            setattr(self.plugin, step, mock.Mock())

    def send(self, event, payload=None, state=None):
        self.plugin.on_event(event, payload if state is None else {"state_id": state})

    def state(self, *states):
        for state in states:
            self.send("PrinterStateChanged", state=state)

    @property
    def job(self):
        printJob = self.plugin._currentPrintJobModel
        return printJob.filePathName, printJob.fileName, printJob.fileSize

    def captured(self):
        payload = self.plugin._capturePrintJobData.call_args.args[1]
        return payload["path"], payload["name"], payload["size"]

    def test_theSecondStartKeepsTheFolder(self):
        for wrongEnd in ("PrintDone", "PrintCancelled", None):
            for second in (NAME, PATH):
                with self.subTest(wrongEnd=wrongEnd, second=second):
                    self.send("PrintStarted", named(PATH, 7))
                    self.state("STARTING")
                    if wrongEnd is not None:
                        self.send(wrongEnd, named(PATH, 7))
                    self.state("OPERATIONAL")
                    self.now += 40
                    self.send("PrintStarted", named(second))
                    self.state("STARTING")
                    self.send("FileSelected", named(NAME))
                    self.state("PRINTING")
                    self.assertEqual(self.job, (PATH, NAME, 7))

                    self.send("PrintDone", named(NAME))
                    self.assertEqual(self.captured(), (PATH, NAME, 7))
                    self.now += 3600

    def test_anotherPrintHasItsOwnPlace(self):
        def lateStart():
            self.now += SECOND_START_IN_SECONDS

        def printedBefore():
            self.state("PRINTING")
            self.send("PrintDone", named(PATH, 7))

        for between in (lateStart, printedBefore):
            with self.subTest(between=between.__name__):
                self.send("PrintStarted", named(PATH, 7))
                between()
                self.state("OPERATIONAL")
                self.send("PrintStarted", named(NAME, 9))
                self.assertEqual(self.job, (NAME, NAME, 9))
                self.now += 3600

        self.send("PrintStarted", named(PATH, 7))
        self.state("OPERATIONAL")
        self.send("PrintStarted", named(OTHER, 9))
        self.assertEqual(self.job, (OTHER, OTHER, 9))

    def test_aLocalFileOfTheSameNameIsAnotherFile(self):
        self.send("PrintStarted", dict(named(PATH, 7), origin="local"))
        self.state("OPERATIONAL")
        self.send("PrintStarted", dict(named(NAME, 9), origin="local"))
        self.assertEqual(self.job, (NAME, NAME, 9))

    def test_aPauseKeepsTheJob(self):
        self.send("PrintStarted", named(PATH, 7))
        self.state("PRINTING", "PAUSED")
        printJob = self.plugin._currentPrintJobModel
        self.send("PrintStarted", named(NAME))
        self.assertIs(self.plugin._currentPrintJobModel, printJob)
        self.assertEqual(self.job, (PATH, NAME, 7))

    def test_aPrintStartedAtThePrinterIsStoredUnderItsOwnName(self):
        for before in (NAME, "???"):
            with self.subTest(before=before):
                self.plugin._rememberFileDataAtStartAsync.reset_mock()
                self.send("PrintStarted", named(before, 7))
                printJob = self.plugin._currentPrintJobModel
                printJob.slicerSettingsAtStart = "; of = another file"
                for _ in range(2):
                    self.send("FileSelected", named(OTHER, 9))
                self.state("PRINTING")

                self.assertIs(self.plugin._currentPrintJobModel, printJob)
                self.assertEqual(self.job, (OTHER, OTHER, 9))
                self.assertIsNone(printJob.slicerSettingsAtStart)
                # once for the start, once for the file
                self.assertEqual(self.plugin._rememberFileDataAtStartAsync.call_count, 2)
                self.send("PrintDone", named(OTHER, 9))
                self.assertEqual(self.captured(), (OTHER, OTHER, 9))

    def test_noOtherSelectionChangesTheJob(self):
        self.send("FileSelected", named(OTHER))
        self.assertIsNone(self.plugin._currentPrintJobModel)

        self.send("PrintStarted", named(PATH, 7))
        self.send("FileSelected", named(OTHER, owner="someone"))
        self.send("FileSelected", named("???"))
        self.assertEqual(self.job, (PATH, NAME, 7))

        self.state("OPERATIONAL")
        self.send("PrintStarted", dict(named(PATH, 7), origin="local"))
        self.send("FileSelected", named(OTHER))
        self.assertEqual(self.job, (PATH, NAME, 7))


class ReadPrinterFileTestCase(unittest.TestCase):
    """The file is read where the printer has it."""

    def setUp(self):
        self.listing = {}
        self.refused = set()
        self.plugin = createPluginForSlicerSettings()
        self.connection = self.plugin._printer._connection
        self.connection.get_printer_files.side_effect = lambda: list(
            self.listing.values()
        )
        self.connection.download_printer_file.side_effect = self.download
        files = self.plugin._file_manager
        files.file_exists.side_effect = lambda origin, path: path in self.listing
        files.read_file.side_effect = self.readListedFile
        self.plugin._readJobFilamentUsageFromPeer = mock.Mock(return_value={})
        self.plugin._readFilePreviewImage = mock.Mock(return_value=b"png")
        self.asked = []
        self.failure = REFUSED

    def listed(self, *paths):
        for day, path in enumerate(paths, start=1):
            date = datetime.datetime(2026, 1, day)
            self.listing[path] = SimpleNamespace(path=path, date=date, size=day)

    def readListedFile(self, origin, path):
        # as OctoPrint does
        if path not in self.listing:
            raise RuntimeError("File cannot be found")
        return self.download(path)

    def download(self, path):
        self.asked.append(path)
        if path in self.refused:
            raise downloadError(self.failure)
        return io.BytesIO(("; read = %s\n" % path + BAMBU_GCODE).encode())

    def rememberFrom(self, path):
        printJob = createStartedPrintJob("printer", path)
        self.plugin._currentPrintJobModel = printJob
        self.plugin._rememberFileDataAtStart(printJob, "printer", path)
        return printJob

    def test_aFileOnTheListIsReadThere(self):
        self.listed(NAME, PATH)
        for path in (PATH, NAME):
            with self.subTest(path=path):
                self.asked.clear()
                printJob = self.rememberFrom(path)
                self.assertEqual(self.asked, [path])
                self.assertIn("; read = " + path, printJob.slicerSettingsAtStart)
                self.assertEqual(printJob.filePathName, path)

    def test_aNewFileIsNotMistakenForAnOlderOneInAFolder(self):
        self.listed(PATH)
        printJob = self.rememberFrom(NAME)
        self.assertEqual(self.asked, [NAME])
        self.assertIn("; read = " + NAME, printJob.slicerSettingsAtStart)
        self.assertEqual(printJob.filePathName, NAME)

    def test_aRefusedFileIsTheNewestOfThatName(self):
        self.listed("old/" + NAME, PATH, "model/" + OTHER)
        self.refused.add(NAME)
        printJob = self.rememberFrom(NAME)

        self.assertEqual(self.asked, [NAME, PATH])
        self.assertIn("; read = " + PATH, printJob.slicerSettingsAtStart)
        self.assertEqual((printJob.filePathName, printJob.fileSize), (PATH, 2))
        self.plugin._readFilePreviewImage.assert_called_once_with("printer", PATH)

    def test_aFileThatCannotBeReadKeepsItsName(self):
        for paths, failure in [
            (["model/" + OTHER], REFUSED),
            ([PATH], TimeoutError("timed out")),
        ]:
            with self.subTest(paths=paths, failure=failure):
                self.asked.clear()
                self.listing.clear()
                self.listed(*paths)
                self.refused.add(NAME)
                self.failure = failure
                printJob = self.rememberFrom(NAME)

                self.assertEqual(self.asked, [NAME])
                self.assertIsNone(printJob.slicerSettingsAtStart)
                self.assertEqual(printJob.filePathName, NAME)
                self.assertEqual(printJob.previewImageAtStart, b"png")

    def test_anOutdatedListChangesNothing(self):
        self.listed(PATH)
        self.refused.update((NAME, PATH))
        printJob = self.rememberFrom(NAME)
        self.assertEqual(self.asked, [NAME, PATH])
        self.assertEqual(printJob.filePathName, NAME)

    def test_aPathInsideThePrinterIsNotAskedFor(self):
        self.listed("model/plate_1.gcode")
        self.refused.add("/data/plate_1.gcode")
        printJob = self.rememberFrom("/data/plate_1.gcode")
        self.connection.download_printer_file.assert_not_called()
        self.assertEqual(printJob.filePathName, "/data/plate_1.gcode")

    def test_theFileNamedBeforeIsNotRead(self):
        printJob = createStartedPrintJob("printer", OTHER)
        self.plugin._currentPrintJobModel = printJob
        self.plugin._rememberFileDataAtStart(printJob, "printer", NAME)
        self.assertEqual(self.asked, [])
        self.assertIsNone(printJob.previewImageAtStart)


class ReportOfAnotherPluginTestCase(DatabaseTestCase):
    def test_aReportWithoutTheFolderIsOfTheJob(self):
        for reported, stored, expected in [
            (NAME, PATH, True),
            (PATH, NAME, True),
            (OTHER, PATH, False),
        ]:
            with self.subTest(reported=reported, stored=stored):
                plugin = createPluginWaitingForReports()
                printJob = self.createStoredPrintJob()
                printJob.filePathName = stored
                printJob.save()
                self.waitFor(plugin, printJob)
                plugin._onMaintenanceReportByPeer(
                    {"apiVersion": 1, "job": {"path": reported}}
                )
                updated = plugin._databaseManager.updatedPrintJobs
                self.assertEqual(len(updated), 1 if expected else 0)


if __name__ == "__main__":
    unittest.main()
