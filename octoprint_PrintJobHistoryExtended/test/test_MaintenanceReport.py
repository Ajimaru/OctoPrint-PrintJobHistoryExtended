"""
Tests for keeping MaintenanceManagerProPlus's maintenance report with the print job.

The plugin class cannot be instantiated without a running OctoPrint, so the methods are
exercised on an instance created without __init__ that provides only what they touch.
"""

import json
import logging
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.dirname(__file__))

from peewee import SqliteDatabase
from test_SpoolManagerUsage import DatabaseTestCase, createPlugin

from octoprint_PrintJobHistoryExtended.DatabaseManager import MODELS, DatabaseManager
from octoprint_PrintJobHistoryExtended.models.PluginMetaDataModel import (
    PluginMetaDataModel,
)


def maintenanceReport(path="cover.gcode", apiVersion=1):
    return {
        "apiVersion": apiVersion,
        "job": {"path": path, "origin": "printer", "status": "success"},
        "startedAt": 1790000000.0,
        "endedAt": 1790014400.0,
        "counters": {"printTime": 14400, "axisX": 120000.0},
        "tasks": [
            {
                "id": 1,
                "name": "Clean the nozzle",
                "counter": "printTime",
                "before": {"progress": 0.5, "status": "ok", "counterProgress": 0.5},
                "after": {"progress": 0.95, "status": "soon", "counterProgress": 0.95},
            }
        ],
    }


class MaintenanceReportTestCase(DatabaseTestCase):
    def test_reportIsStoredWithTheWaitingJob(self):
        plugin = createPlugin()
        printJob = self.createStoredPrintJob()
        self.waitFor(plugin, printJob)
        report = maintenanceReport()

        plugin._onMaintenanceReportByPeer(report)

        self.assertEqual(len(plugin._databaseManager.updatedPrintJobs), 1)
        self.assertEqual(
            json.loads(plugin._databaseManager.updatedPrintJobs[0].maintenanceReport),
            report,
        )
        message = plugin._sendDataToClient.call_args.args[0]
        self.assertEqual(message["action"], "maintenanceReportArrived")
        self.assertEqual(message["databaseId"], printJob.get_id())
        self.assertEqual(json.loads(message["maintenanceReport"]), report)

    def test_reportForAnotherFileIsIgnored(self):
        plugin = createPlugin()
        printJob = self.createStoredPrintJob()
        self.waitFor(plugin, printJob)

        plugin._onMaintenanceReportByPeer(maintenanceReport(path="other.gcode"))

        self.assertEqual(plugin._databaseManager.updatedPrintJobs, [])
        plugin._sendDataToClient.assert_not_called()

    def test_reportWithoutWaitingJobIsIgnored(self):
        plugin = createPlugin()
        self.createStoredPrintJob()

        plugin._onMaintenanceReportByPeer(maintenanceReport())

        self.assertEqual(plugin._databaseManager.updatedPrintJobs, [])

    def test_unsupportedOrMissingReportIsIgnored(self):
        plugin = createPlugin()
        printJob = self.createStoredPrintJob()
        self.waitFor(plugin, printJob)

        plugin._onMaintenanceReportByPeer(None)
        plugin._onMaintenanceReportByPeer(maintenanceReport(apiVersion=0))

        self.assertEqual(plugin._databaseManager.updatedPrintJobs, [])


class UpgradeFrom10To11TestCase(unittest.TestCase):
    def setUp(self):
        self.database = SqliteDatabase(":memory:")
        self.database.bind(MODELS)
        self.database.connect()
        self.database.create_tables(MODELS)
        self.database.execute_sql(
            "ALTER TABLE pjh_printjobmodel DROP COLUMN maintenanceReport"
        )
        PluginMetaDataModel.create(
            key=PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION, value="10"
        )
        self.databaseManager = DatabaseManager(logging.getLogger("test"), False)
        self.databaseManager._database = self.database

    def tearDown(self):
        self.database.close()

    def columnNames(self):
        return [column.name for column in self.database.get_columns("pjh_printjobmodel")]

    def test_addsTheColumnAndTheVersion(self):
        self.databaseManager._upgradeFrom10To11()

        self.assertIn("maintenanceReport", self.columnNames())
        version = PluginMetaDataModel.get(
            PluginMetaDataModel.key == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
        )
        self.assertEqual(version.value, "11")

    def test_aSecondRunChangesNothing(self):
        self.databaseManager._upgradeFrom10To11()
        self.databaseManager._upgradeFrom10To11()

        self.assertEqual(self.columnNames().count("maintenanceReport"), 1)


if __name__ == "__main__":
    unittest.main()
