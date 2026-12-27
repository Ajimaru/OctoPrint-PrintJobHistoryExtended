"""
Tests for the ISO 8601 dates of the CSV export and the import of old dd.mm.yyyy files.
"""

import datetime
import logging
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from octoprint_PrintJobHistoryExtended.common import CSVExportImporter
from octoprint_PrintJobHistoryExtended.common.CSVExportImporter import (
    DateTimeCSVFormattorParser,
    parseCSVDateTime,
)


class FakePrintJob:
    pass


class DateTimeCSVFormatTest(unittest.TestCase):
    def test_exportWritesIso8601(self):
        printJob = FakePrintJob()
        printJob.printStartDateTime = datetime.datetime(2025, 1, 4, 14, 19, 33)
        value = DateTimeCSVFormattorParser().formatValue(printJob, "printStartDateTime")
        self.assertEqual(value, "2025-01-04 14:19:33")

    def test_exportMissingValueIsDash(self):
        printJob = FakePrintJob()
        printJob.printEndDateTime = None
        parser = DateTimeCSVFormattorParser()
        self.assertEqual(parser.formatValue(printJob, "printEndDateTime"), "-")
        self.assertEqual(parser.formatValue(printJob, "missing"), "-")

    def test_headerNamesTheIsoFormat(self):
        self.assertEqual(
            CSVExportImporter.COLUMN_START_DATETIME,
            "Start Datetime [yyyy-mm-dd hh:mm:ss]",
        )
        self.assertEqual(
            CSVExportImporter.COLUMN_END_DATETIME, "End Datetime [yyyy-mm-dd hh:mm:ss]"
        )

    def test_parseIsoVariants(self):
        expected = datetime.datetime(2025, 1, 4, 14, 19)
        self.assertEqual(parseCSVDateTime("2025-01-04 14:19"), expected)
        self.assertEqual(parseCSVDateTime("2025-01-04T14:19"), expected)
        self.assertEqual(parseCSVDateTime("2025-01-04 14:19:00"), expected)
        self.assertEqual(parseCSVDateTime(" 2025-01-04 "), datetime.datetime(2025, 1, 4))

    def test_parseLegacyFormats(self):
        self.assertEqual(
            parseCSVDateTime("04.01.2025 14:19"), datetime.datetime(2025, 1, 4, 14, 19)
        )
        self.assertEqual(parseCSVDateTime("04.01.2025"), datetime.datetime(2025, 1, 4))

    def test_parseRejectsGarbage(self):
        with self.assertRaises(ValueError):
            parseCSVDateTime("4/1/2025 14:19")

    def _importCSV(self, content):
        handle, path = tempfile.mkstemp(suffix=".csv")
        with os.fdopen(handle, "w") as csvFile:
            csvFile.write(content)
        errors = []
        jobs = CSVExportImporter.parseCSV(
            path, lambda line: None, errors, logging.getLogger("test")
        )
        return jobs, errors

    def test_importIsoFileWithoutSeconds(self):
        jobs, errors = self._importCSV(
            '"Print result [success canceled failed]","File Name",'
            '"Start Datetime [yyyy-mm-dd hh:mm]","End Datetime [yyyy-mm-dd hh:mm]",'
            '"Duration"\n'
            '"success","a.gcode","2025-01-04 14:19","2025-01-04 14:22","2m56s"\n'
        )
        self.assertEqual(errors, [])
        self.assertEqual(
            jobs[0].printStartDateTime, datetime.datetime(2025, 1, 4, 14, 19)
        )
        self.assertEqual(jobs[0].printEndDateTime, datetime.datetime(2025, 1, 4, 14, 22))

    def test_importLegacyFile(self):
        jobs, errors = self._importCSV(
            '"Print result [success canceled failed]","File Name",'
            '"Start Datetime [dd.mm.yyyy hh:mm]","End Datetime [dd.mm.yyyy hh:mm]",'
            '"Duration"\n'
            '"success","a.gcode","04.01.2025 14:19","04.01.2025 14:22","2m56s"\n'
        )
        self.assertEqual(errors, [])
        self.assertEqual(
            jobs[0].printStartDateTime, datetime.datetime(2025, 1, 4, 14, 19)
        )
        self.assertEqual(jobs[0].printEndDateTime, datetime.datetime(2025, 1, 4, 14, 22))

    def test_exportRoundTrip(self):
        printJob = FakePrintJob()
        printJob.printStartDateTime = datetime.datetime(2026, 12, 19, 8, 5, 7)
        text = DateTimeCSVFormattorParser().formatValue(printJob, "printStartDateTime")
        self.assertEqual(parseCSVDateTime(text), printJob.printStartDateTime)


if __name__ == "__main__":
    unittest.main()
