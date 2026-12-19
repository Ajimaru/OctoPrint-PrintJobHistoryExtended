"""
Tests for the print job whose edit dialog is still to be shown after a print.

Its id used to live in config.yaml, written after every print and cleared again through
the settings API when the dialog was closed. Each write changed OctoPrint's config hash,
so open browsers asked for a page reload on their next reconnect (OllisGit #200).
"""

import logging
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from octoprint_PrintJobHistoryExtended import PrintJobHistoryExtendedPlugin
from octoprint_PrintJobHistoryExtended.common.PendingDialogStore import (
    FILE_NAME,
    PendingDialogStore,
)
from octoprint_PrintJobHistoryExtended.common.SettingsKeys import SettingsKeys

LEGACY_KEY = [SettingsKeys.SETTINGS_KEY_SHOW_PRINTJOB_DIALOG_AFTER_PRINT_JOB_ID]


class FakeSettings:
    """Just enough of OctoPrint's PluginSettings: a flat dict with get/remove."""

    def __init__(self, values):
        self.values = dict(values)

    def get(self, path):
        return self.values.get(path[0])

    def remove(self, path):
        self.values.pop(path[0], None)


def createPlugin(dataFolder, settingsValues=None):
    plugin = PrintJobHistoryExtendedPlugin.__new__(PrintJobHistoryExtendedPlugin)
    plugin._logger = logging.getLogger("test")
    plugin._file_manager = mock.Mock()
    plugin._settings = FakeSettings(settingsValues or {})
    plugin._pendingDialogStore = PendingDialogStore(dataFolder, plugin._logger)
    return plugin


class TempFolderTestCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.folder)


class StoreTestCase(TempFolderTestCase):
    def test_emptyStoreHasNoJob(self):
        self.assertIsNone(PendingDialogStore(self.folder).get())

    def test_setGetClear(self):
        store = PendingDialogStore(self.folder)
        store.set(42)
        self.assertEqual(store.get(), 42)
        # a new instance, as after a restart, reads the same file
        self.assertEqual(PendingDialogStore(self.folder).get(), 42)
        store.clear()
        self.assertIsNone(store.get())
        self.assertFalse(os.path.exists(os.path.join(self.folder, FILE_NAME)))

    def test_clearWithoutFileIsFine(self):
        PendingDialogStore(self.folder).clear()

    def test_brokenFileReadsAsNoJob(self):
        for content in (
            "not json",
            "[1, 2]",
            '{"databaseId": "7"}',
            '{"databaseId": true}',
        ):
            with open(
                os.path.join(self.folder, FILE_NAME), "w", encoding="utf-8"
            ) as file:
                file.write(content)
            with self.subTest(content=content):
                self.assertIsNone(PendingDialogStore(self.folder).get())


class LegacySettingTestCase(TempFolderTestCase):
    def test_idFromConfigYamlIsMovedToTheStore(self):
        plugin = createPlugin(self.folder, {LEGACY_KEY[0]: 17})

        plugin._movePendingDialogOutOfSettings()

        self.assertEqual(plugin._pendingDialogStore.get(), 17)
        self.assertNotIn(LEGACY_KEY[0], plugin._settings.values)

    def test_emptyLegacyValueLeavesTheStoreAlone(self):
        plugin = createPlugin(self.folder, {LEGACY_KEY[0]: None})
        plugin._pendingDialogStore.set(5)

        plugin._movePendingDialogOutOfSettings()

        self.assertEqual(plugin._pendingDialogStore.get(), 5)
        self.assertNotIn(LEGACY_KEY[0], plugin._settings.values)


class DialogModeTestCase(TempFolderTestCase):
    def itemFor(self, mode, status):
        plugin = createPlugin(
            self.folder,
            {SettingsKeys.SETTINGS_KEY_SHOWPRINTJOBDIALOGAFTERPRINT_MODE: mode},
        )
        printJob = mock.Mock(printStatusResult=status)
        with mock.patch(
            "octoprint_PrintJobHistoryExtended.TransformPrintJob2JSON.transformPrintJobModel",  # noqa: E501
            return_value={"databaseId": 1},
        ):
            return plugin._printJobItemForDialogAfterPrint(printJob)

    def test_modes(self):
        successful = SettingsKeys.KEY_SHOWPRINTJOBDIALOGAFTERPRINT_MODE_SUCCESSFUL
        failed = SettingsKeys.KEY_SHOWPRINTJOBDIALOGAFTERPRINT_MODE_FAILED
        always = SettingsKeys.KEY_SHOWPRINTJOBDIALOGAFTERPRINT_MODE_ALWAYS
        cases = [
            (successful, "success", True),
            (successful, "failed", False),
            (failed, "failed", True),
            (failed, "canceled", True),
            (failed, "success", False),
            (always, "success", True),
            (always, "canceled", True),
        ]
        for mode, status, shown in cases:
            with self.subTest(mode=mode, status=status):
                self.assertEqual(self.itemFor(mode, status) is not None, shown)

    def test_deletedJobIsNotShown(self):
        plugin = createPlugin(self.folder)
        self.assertIsNone(plugin._printJobItemForDialogAfterPrint(None))


class SettingsDefaultsTestCase(unittest.TestCase):
    def test_pendingIdIsNoLongerASetting(self):
        plugin = PrintJobHistoryExtendedPlugin.__new__(PrintJobHistoryExtendedPlugin)
        plugin._plugin_version = "test"
        plugin._settings = mock.Mock()
        self.assertNotIn(LEGACY_KEY[0], plugin.get_settings_defaults())


if __name__ == "__main__":
    unittest.main()
