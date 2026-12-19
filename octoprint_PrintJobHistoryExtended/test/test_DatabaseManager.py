import json
import logging
import shutil
import tempfile
import unittest
from unittest import mock

from octoprint_PrintJobHistoryExtended import CostModel, DatabaseManager
from octoprint_PrintJobHistoryExtended.api import (
    TransformPrintJob2JSON,
    TransformSlicerSettings2JSON,
)
from octoprint_PrintJobHistoryExtended.common import CSVExportImporter, StringUtils
from octoprint_PrintJobHistoryExtended.models.FilamentModel import FilamentModel
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel
from octoprint_PrintJobHistoryExtended.services.SlicerSettingsService import (
    SlicerSettingsService,
)


class TestDatabase(unittest.TestCase):
    def setUp(self):
        self.init_database()

    def tearDown(self):
        self.databaseManager.closeDatabase()
        shutil.rmtree(self.databaselocation)

    def _clientOutput(self, message1, message2):
        print(message1)
        print(message2)

    def init_database(self):
        # a throw-away database per test, so the tests need no personal OctoPrint install
        self.databaselocation = tempfile.mkdtemp()
        testLogger = logging.getLogger("testLogger")
        self.databaseManager = DatabaseManager(testLogger, False)
        self.databaseManager.initDatabase(self.databaselocation, self._clientOutput)

    def _insertPrintJob(self, fileName, startDateTime):
        printJob = PrintJobModel()
        printJob.fileName = fileName
        printJob.fileOrigin = "local"
        printJob.printStartDateTime = StringUtils.transformToDateTimeOrNone(startDateTime)
        printJob.duration = 3600
        totalFilament = FilamentModel()
        totalFilament.toolId = "total"
        printJob.addFilamentModel(totalFilament)
        toolFilament = FilamentModel()
        toolFilament.toolId = "tool0"
        printJob.addFilamentModel(toolFilament)
        return self.databaseManager.insertPrintJob(printJob)

    def _insertTwoJobs(self):
        rocket = self._insertPrintJob("Rocket.gcode", "12.03.2013 14:45")
        benchy = self._insertPrintJob("Benchy.gcode", "13.03.2013 09:10")
        return rocket, benchy

    def test_queryJobs(self):
        rocket, benchy = self._insertTwoJobs()
        tableQuery = {
            "from": 0,
            "to": 250,
            "sortColumn": "fileName",
            "sortOrder": "desc",
            "filterName": "all",
            "startDate": "",
            "endDate": "",
        }

        allJobsModels = self.databaseManager.loadPrintJobsByQuery(tableQuery)
        allJobsAsList = TransformPrintJob2JSON.transformAllPrintJobModels(
            allJobsModels, mock.Mock()
        )

        self.assertEqual(
            ["Rocket.gcode", "Benchy.gcode"], [job["fileName"] for job in allJobsAsList]
        )
        self.assertEqual([rocket, benchy], [job["databaseId"] for job in allJobsAsList])
        self.assertEqual(
            "12.03.2013 14:45", allJobsAsList[0]["printStartDateTimeFormatted"]
        )
        self.assertEqual(2, self.databaseManager.countPrintJobsByQuery(tableQuery))

    def test_statistics(self):
        self._insertTwoJobs()
        tableQuery = {
            "from": 0,
            "to": 100,
            "sortColumn": "filename",
            "sortOrder": "asc",
            "filterName": "all",
        }

        stats = self.databaseManager.calculatePrintJobsStatisticByQuery(tableQuery)

        self.assertEqual(2, stats["printJobCount"])
        self.assertTrue(stats["fromToDate"].startswith("12.03.2013 14:45"))

    def test_loadSelected(self):
        rocket, benchy = self._insertTwoJobs()

        allJobsModels = self.databaseManager.loadSelectedPrintJobs(
            "%d, %d, 9999" % (benchy, rocket)
        )

        self.assertEqual({rocket, benchy}, {job.databaseId for job in allJobsModels})

    def test_compareJobSettings(self):
        rocket, benchy = self._insertTwoJobs()
        for databaseId, layerHeight in ((rocket, "0.2"), (benchy, "0.3")):
            printJob = self.databaseManager.loadPrintJob(databaseId)
            printJob.slicerSettingsAsText = (
                "; layer_height = " + layerHeight + "\n; nozzle = 0.4\n"
            )
            self.databaseManager.updatePrintJob(printJob)

        jobsToCompare = []
        for job in self.databaseManager.loadSelectedPrintJobs("%d,%d" % (rocket, benchy)):
            settingsForCompare = SlicerSettingsService.SlicerSettingsJob()
            settingsForCompare.databaseId = job.databaseId
            settingsForCompare.fileName = job.fileName
            settingsForCompare.slicerSettingsAsText = job.slicerSettingsAsText
            jobsToCompare.append(settingsForCompare)

        compareResult = SlicerSettingsService(
            logging.getLogger("testLogger")
        ).compareSlicerSettings(jobsToCompare, ";(.*)=(.*)\n;   (.*),(.*)")
        compareResultAsJson = json.loads(
            TransformSlicerSettings2JSON.transformSlicerSettingsCompareResult(
                compareResult
            )
        )

        self.assertEqual(["layer_height", "nozzle"], compareResultAsJson["allKeys"])
        heights = {
            job["keyValuesSettings"]["layer_height"]["value"]
            for job in compareResultAsJson["slicerSettingsJobList"]
        }
        self.assertEqual({"0.2", "0.3"}, heights)

    def test_deletePrintJob(self):
        rocket, benchy = self._insertTwoJobs()

        self.databaseManager.deletePrintJob(rocket)

        self.assertIsNone(self.databaseManager.loadPrintJob(rocket))
        self.assertIsNotNone(self.databaseManager.loadPrintJob(benchy))

    def test_csvExportPrinjob(self):
        self.assertIsNotNone(self._insertPrintJob("Rocket.gcode", "12.03.2013 14:45"))
        self.assertIsNotNone(self._insertPrintJob("Benchy.gcode", "13.03.2013 09:10"))

        # selectedDatabaseIds = flask.request.values["databaseIds"]
        # allJobsModels = self._databaseManager.loadSelectedPrintJobs(selectedDatabaseIds)
        allJobsModels = self.databaseManager.loadAllPrintJobs()

        csvLines = list(CSVExportImporter.transform2CSV(allJobsModels))

        self.assertEqual(
            len(csvLines), 3, "one header line and one line per job expected"
        )
        self.assertIn('"File Name"', csvLines[0])
        # newest job first, like in the table
        self.assertIn('"Benchy.gcode"', csvLines[1])
        self.assertIn('"Rocket.gcode"', csvLines[2])

    def test_costsAreStoredWithTheJob(self):
        rocket, _ = self._insertTwoJobs()
        printJob = self.databaseManager.loadPrintJob(rocket)
        self.assertIsNone(printJob.getCosts())

        newCostModel = CostModel()
        newCostModel.totalCosts = 1.234
        printJob.setCosts(newCostModel)
        self.databaseManager.updatePrintJob(printJob)

        printJob = self.databaseManager.loadPrintJob(rocket)
        self.assertAlmostEqual(1.234, printJob.getCosts().totalCosts)

        printJob.getCosts().totalCosts = 2.567
        self.databaseManager.updatePrintJob(printJob)

        self.assertAlmostEqual(
            2.567, self.databaseManager.loadPrintJob(rocket).getCosts().totalCosts
        )

    def test_loadPrintJobWithAssociations(self):
        rocket, _ = self._insertTwoJobs()

        printJobModel = self.databaseManager.loadPrintJob(rocket)

        self.assertEqual("Rocket.gcode", printJobModel.fileName)
        self.assertEqual(
            ["tool0", "total"],
            sorted(f.toolId for f in printJobModel._getFilamentModelsFromAsso()),
        )


if __name__ == "__main__":
    unittest.main()

#
# type = "ppostgres"
# host="localhost"
# port="5432"
# databaseName="rainbow_database"
# username = "unicorn_user"
# password = "magical_password"
# result = databaseManager.testConnection(type, host, port, databaseName, username,
#     password)
# print(result)


# printJob = databaseManager.loadPrintJob(1)
# # python2 -> unicode
# # python3 -> str (es gibt kein unicode)
# fileName = printJob.fileName
# convert(fileName)
# fileSize = printJob.fileSize
# convert(fileSize)
# printStartDateTime = printJob.printStartDateTime
# convert(printStartDateTime)
# diameter = printJob.loadFilamentFromAssoziation().diameter
# convert(diameter)

# currentScheme = 1
# targetScheme = 5
#
# databaseManager._upgradeDatabase(currentScheme, targetScheme)
