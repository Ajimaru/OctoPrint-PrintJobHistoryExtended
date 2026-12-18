"""
Tests that the statistic counts the filament of recorded and of imported jobs.

Recorded jobs store one filament entry per tool plus a "total"; CSV-imported jobs store
only the "total". The statistic used to skip every "total", so imported jobs added
0 m / 0 g and no material or spool.
"""

import logging
import shutil
import tempfile
import unittest

from octoprint_PrintJobHistoryExtended import DatabaseManager
from octoprint_PrintJobHistoryExtended.common import StringUtils
from octoprint_PrintJobHistoryExtended.DatabaseManager import filamentsForStatistic
from octoprint_PrintJobHistoryExtended.models.FilamentModel import FilamentModel
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel


def filament(toolId, length=None, weight=None, material=None, spoolName=None):
    model = FilamentModel()
    model.toolId = toolId
    model.usedLength = length
    model.usedWeight = weight
    model.material = material
    model.spoolName = spoolName
    return model


class TestFilamentsForStatistic(unittest.TestCase):
    def test_recorded_jobs_count_their_tools_only(self):
        tools = [filament("tool0"), filament("tool1")]
        self.assertEqual(tools, filamentsForStatistic([filament("total")] + tools))

    def test_imported_jobs_count_their_total(self):
        total = filament("total")
        self.assertEqual([total], filamentsForStatistic([total]))

    def test_a_job_without_filament_counts_nothing(self):
        self.assertEqual([], filamentsForStatistic([]))


class TestStatisticWithImportedJobs(unittest.TestCase):
    def setUp(self):
        self.location = tempfile.mkdtemp()
        self.databaseManager = DatabaseManager(logging.getLogger("test"), False)
        self.databaseManager.initDatabase(self.location, lambda *args: None)

    def tearDown(self):
        self.databaseManager.closeDatabase()
        shutil.rmtree(self.location)

    def insertJob(self, fileName, start, filaments):
        job = PrintJobModel()
        job.fileName = fileName
        job.fileOrigin = "local"
        job.printStartDateTime = StringUtils.transformToDateTimeOrNone(start)
        job.printEndDateTime = StringUtils.transformToDateTimeOrNone(start)
        job.duration = 600
        job.statusResult = "success"
        for model in filaments:
            job.addFilamentModel(model)
        self.databaseManager.insertPrintJob(job)

    def test_imported_and_recorded_jobs_are_both_counted(self):
        # recorded: per tool plus total (same values), imported: total only
        self.insertJob(
            "recorded.gcode",
            "02.01.2026 10:00",
            [
                filament("total", 1000.0, 3.0, "PLA", "Black"),
                filament("tool0", 1000.0, 3.0, "PLA", "Black"),
            ],
        )
        self.insertJob(
            "imported.gcode",
            "03.01.2026 10:00",
            [filament("total", 2000.0, 6.0, "PETG", "Blue")],
        )
        statistic = self.databaseManager.calculatePrintJobsStatisticByQuery(
            {
                "from": 0,
                "to": 50,
                "sortColumn": "printStartDateTime",
                "sortOrder": "desc",
                "filterName": "all",
                "startDate": "",
                "endDate": "",
            }
        )
        self.assertEqual(2, statistic["printJobCount"])
        self.assertEqual("3.00m", statistic["usedLength"])
        self.assertEqual("9.00g", statistic["usedWeight"])
        self.assertIn("PLA", statistic["material"])
        self.assertIn("PETG", statistic["material"])
        self.assertIn("Blue", statistic["spools"])


if __name__ == "__main__":
    unittest.main()
