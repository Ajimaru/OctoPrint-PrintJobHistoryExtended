"""
Tests for the cost columns of the CSV export and import.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from octoprint_PrintJobHistoryExtended.common.CSVExportImporter import (
    ALL_COLUMNS,
    ALL_COLUMNS_SORTED,
    COLUMN_OTHER_COSTS,
    COLUMN_SPARE_PARTS_COSTS,
    CostsCSVFormattorParser,
)
from octoprint_PrintJobHistoryExtended.models.CostModel import CostModel


class FakePrintJob:
    def __init__(self, costs=None):
        self.costs = costs

    def getCosts(self):
        return self.costs

    def setCosts(self, costs):
        self.costs = costs


class CostColumnsTest(unittest.TestCase):
    def test_sparePartsColumnSitsBeforeOtherCost(self):
        self.assertEqual(
            ALL_COLUMNS_SORTED.index(COLUMN_SPARE_PARTS_COSTS) + 1,
            ALL_COLUMNS_SORTED.index(COLUMN_OTHER_COSTS),
        )
        self.assertIn(COLUMN_SPARE_PARTS_COSTS, ALL_COLUMNS)

    def test_sparePartsCostIsExportedAndImported(self):
        costs = CostModel()
        costs.sparePartsCost = 0.42
        parser = CostsCSVFormattorParser()

        exported = parser.formatValue(FakePrintJob(costs), "sparePartsCost")
        self.assertEqual(float(exported), 0.42)
        self.assertEqual(
            parser.formatValue(FakePrintJob(CostModel()), "sparePartsCost"), "-"
        )

        printJob = FakePrintJob()
        errors = []
        parser.parseAndAssignFieldValue(
            COLUMN_SPARE_PARTS_COSTS, "sparePartsCost", exported, printJob, errors, 2
        )
        self.assertEqual([], errors)
        self.assertEqual(printJob.costs.sparePartsCost, 0.42)


if __name__ == "__main__":
    unittest.main()
