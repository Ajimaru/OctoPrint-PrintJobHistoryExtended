"""
Tests for reading the temperature column of a CSV import.
"""

import os
import sys
import unittest
import warnings

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from octoprint_PrintJobHistoryExtended.common import CSVExportImporter
from octoprint_PrintJobHistoryExtended.common.CSVExportImporter import (
    TemperaturCSVFormattorParser,
)


class FakePrintJob:
    def __init__(self):
        self.temperatures = []

    def addTemperatureModel(self, model):
        self.temperatures.append(model)


class TemperatureCSVFormatTest(unittest.TestCase):
    def test_moduleCompilesWithoutSyntaxWarnings(self):
        with open(CSVExportImporter.__file__, encoding="utf-8") as sourceFile:
            source = sourceFile.read()
        with warnings.catch_warnings():
            warnings.simplefilter("error", SyntaxWarning)
            compile(source, CSVExportImporter.__file__, "exec")

    def test_bedAndToolTemperatureAreRead(self):
        printJob = FakePrintJob()
        errors = []
        TemperaturCSVFormattorParser().parseAndAssignFieldValue(
            "Temperature", "temperatures", "bed:60.5 tool1:215", printJob, errors, 2
        )

        self.assertEqual([], errors)
        self.assertEqual(
            [("bed", 60.5), ("tool1", 215.0)],
            [(model.sensorName, model.sensorValue) for model in printJob.temperatures],
        )

    def read(self, value):
        printJob = FakePrintJob()
        errors = []
        TemperaturCSVFormattorParser().parseAndAssignFieldValue(
            "Temperature", "temperatures", value, printJob, errors, 3
        )
        return [(m.sensorName, m.sensorValue) for m in printJob.temperatures], errors

    def test_bedOnlyAsExportedIsRead(self):
        # the export ends every pair with a blank
        self.assertEqual(([("bed", 60.0)], []), self.read("bed:60.0 "))

    def test_everySensorInAnyOrderIsRead(self):
        self.assertEqual(
            (
                [("tool1", 205.0), ("bed", 55.0), ("tool10", 190.5), ("chamber", 40.0)],
                [],
            ),
            self.read("tool1:205 bed:55 tool10:190.5 chamber:40.0"),
        )

    def test_unknownTemperatureIsKept(self):
        # the capture stores "-" when the printer reported no temperature
        self.assertEqual(
            ([("bed", 60.0), ("tool0", "-")], []), self.read("bed:60.0 tool0:-")
        )

    def test_oneBrokenPairRejectsTheWholeValue(self):
        temperatures, errors = self.read("bed:60 tool0:hot")

        self.assertEqual([], temperatures)
        self.assertEqual(1, len(errors))
        self.assertTrue(errors[0].startswith("[3] Wrong temperature format"))

    def test_exportedTemperaturesReadBack(self):
        class Temperature:
            def __init__(self, sensorName, sensorValue):
                self.sensorName = sensorName
                self.sensorValue = sensorValue

        class StoredJob:
            allTemperatures = [Temperature("bed", 60.0), Temperature("tool0", "-")]

        exported = TemperaturCSVFormattorParser().formatValue(
            StoredJob(), "allTemperatures"
        )

        self.assertEqual("bed:60.0 tool0:- ", exported)
        self.assertEqual(([("bed", 60.0), ("tool0", "-")], []), self.read(exported))

    def test_otherFormatIsReported(self):
        printJob = FakePrintJob()
        errors = []
        TemperaturCSVFormattorParser().parseAndAssignFieldValue(
            "Temperature", "temperatures", "bed=60 tool0=200", printJob, errors, 7
        )

        self.assertEqual([], printJob.temperatures)
        self.assertEqual(1, len(errors))
        self.assertTrue(errors[0].startswith("[7]"))


if __name__ == "__main__":
    unittest.main()
