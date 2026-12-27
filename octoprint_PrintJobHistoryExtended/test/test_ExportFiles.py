"""Names and content of the files the plugin hands out, and the size of uploads."""

# pylint: disable=protected-access,redefined-outer-name

import inspect
import json
import os
import re
import sqlite3
import sys
from unittest import mock

import pytest

from octoprint_PrintJobHistoryExtended import PrintJobHistoryExtendedPlugin as Plugin
from octoprint_PrintJobHistoryExtended.common import FileNames
from octoprint_PrintJobHistoryExtended.DatabaseManager import (
    CURRENT_DATABASE_SCHEME_VERSION,
    DatabaseManager,
)

API = "octoprint_PrintJobHistoryExtended.api.PrintJobHistoryExtendedAPI"
# The package offers the class under the name of its module.
databaseModule = sys.modules[DatabaseManager.__module__]
NOW = r"\d{8}-\d{4}"
VERSION = "V" + str(CURRENT_DATABASE_SCHEME_VERSION)


@pytest.fixture
def get(plugin, request_context):
    """Call the handler of a GET route as an administrator."""

    def call(handler, *args, **query):
        with mock.patch(API + ".Permissions"), request_context(query=query):
            response = inspect.unwrap(getattr(Plugin, handler))(plugin, *args)
            response.direct_passthrough = False
            response.get_data()
            response.close()
            return response

    return call


def file_name(response):
    """The name the browser saves an answer under."""
    disposition = response.headers["Content-Disposition"]
    return re.fullmatch(r"attachment; filename=(\S+)", disposition).group(1)


def test_a_name_that_is_taken_gets_a_number(tmp_path):
    names = []
    for _ in range(3):
        names.append(FileNames.unusedFileName(str(tmp_path), "jobs-1.csv"))
        (tmp_path / names[-1]).write_text("")

    assert names == ["jobs-1.csv", "jobs-1-2.csv", "jobs-1-3.csv"]


@pytest.mark.parametrize(
    "purpose, name",
    [
        ("import", "PrintJobHistoryExtended-backup-before-import-20260131-1430.db"),
        ("upgrade", "PrintJobHistoryExtended-backup-before-upgrade-V12-20260131-1430.db"),
        (None, "printJobHistoryExtended-backup-V12-20260131-1430.db"),
        ("../x", "printJobHistoryExtended-backup-V12-20260131-1430.db"),
    ],
)
def test_a_backup_is_downloaded_under_the_name_of_its_purpose(purpose, name):
    onDisk = "printJobHistoryExtended-backup-V12-20260131-1430.db"

    assert FileNames.backupDownloadName(onDisk, purpose) == name


def test_other_backups_keep_their_name():
    for name in (
        "printJobHistoryExtended-backup-20260131-1430-V12.db",
        "PrintJobHistoryExtended-backup-before-import-20260131-1430.sql",
    ):
        assert FileNames.backupDownloadName(name, "import") == name


@pytest.mark.parametrize(
    "handler, args, query, name",
    [
        ("get_exportPrintJobHistoryData", ["CSV"], {}, "print-jobs-NOW.csv"),
        (
            "get_exportPrintJobHistoryData",
            ["CSV"],
            {"databaseIds": "1"},
            "print-jobs-selected-NOW.csv",
        ),
        (
            "get_exportPrintJobHistoryData",
            ["CSV"],
            {"instanceName": "all"},
            "print-jobs-NOW.csv",
        ),
        ("get_sampleCSV", [], {}, "print-jobs-example.csv"),
        ("get_download_database", [], {}, "database-NOW.db"),
    ],
)
def test_exports_are_named_after_their_content(get, handler, args, query, name):
    pattern = "PrintJobHistoryExtended-" + re.escape(name).replace("NOW", NOW)

    assert re.fullmatch(pattern, file_name(get(handler, *args, **query)))


def test_the_export_of_the_former_plugin_is_named_after_it(plugin, get):
    folder = os.path.join(plugin.get_plugin_data_folder(), "..", "printhistory")
    os.makedirs(folder)
    with sqlite3.connect(os.path.join(folder, "history.db")) as history:
        history.execute("CREATE TABLE print_history(timestamp REAL)")

    response = get("get_exportPrintJobHistoryData", "legacyPrintHistory")

    assert re.fullmatch(
        "PrintJobHistoryExtended-print-history-jobs-" + NOW + r"\.csv",
        file_name(response),
    )


@pytest.mark.parametrize(
    "query, content",
    [
        ({}, "sql-dump"),
        ({"purpose": "upgrade"}, "backup-before-upgrade-V8"),
        ({"purpose": "other"}, "sql-dump"),
    ],
)
def test_a_dump_is_named_after_its_purpose(plugin, get, query, content):
    dump = "-- PrintJobHistoryExtended MySQL dump\n-- schemeVersion: 8\n"
    plugin._databaseManager.exportMySQLDatabaseDump = mock.Mock(
        return_value={"success": True, "dump": dump, "errorMessage": None}
    )

    response = get("get_export_database_dump", **query)

    assert re.fullmatch(
        "PrintJobHistoryExtended-" + content + "-" + NOW + r"\.sql", file_name(response)
    )


def test_a_failed_backup_does_not_say_where(plugin):
    failure = OSError("/home/pi/.octoprint is full")
    with mock.patch.object(
        plugin._databaseManager, "backupDatabaseFile", side_effect=failure
    ):
        result = plugin._databaseManager.createLocalDatabaseBackup()

    assert result["success"] is False
    assert result["errorMessage"] == "Could not create the database file backup."


# --- backup of the local database file


def make_backup(plugin):
    return plugin._databaseManager.createLocalDatabaseBackup()["backupFileName"]


def count_jobs(path):
    with sqlite3.connect(path) as database:
        return database.execute("SELECT count(*) FROM pjh_printjobmodel").fetchone()[0]


def test_backups_sort_by_scheme_version_and_date(plugin):
    assert re.fullmatch(
        "printJobHistoryExtended-backup-" + VERSION + "-" + NOW + r"\.db",
        make_backup(plugin),
    )


def test_a_backup_of_the_same_minute_is_not_reused_once_jobs_were_added(
    plugin, store_job
):
    fileLocation = plugin._databaseManager.getDatabaseFileLocation()
    store_job()
    # Two writes in a row may get the same time.
    written = os.stat(fileLocation).st_mtime
    os.utime(fileLocation, (written - 1, written - 1))
    with mock.patch.object(databaseModule, "datetime") as clock:
        clock.datetime.now.return_value.strftime.return_value = "20260131-1430"
        first = make_backup(plugin)
        again = make_backup(plugin)
        store_job()
        os.utime(fileLocation, (written + 1, written + 1))
        second = make_backup(plugin)

    assert again == first
    assert first == "printJobHistoryExtended-backup-" + VERSION + "-20260131-1430.db"
    folder = os.path.dirname(fileLocation)
    assert second == first.replace(".db", "-2.db")
    assert count_jobs(os.path.join(folder, first)) == 1
    assert count_jobs(os.path.join(folder, second)) == 2


def test_the_downloaded_database_is_complete_while_it_is_written(plugin, get, store_job):
    store_job()
    writer = sqlite3.connect(plugin._databaseManager.getDatabaseFileLocation())
    writer.execute("PRAGMA cache_size = 1")
    writer.execute("BEGIN IMMEDIATE")
    # Changed, but neither committed nor undone.
    writer.execute("UPDATE pjh_printjobmodel SET fileName = 'half'")
    try:
        response = get("get_download_database")
    finally:
        writer.rollback()
        writer.close()

    copied = os.path.join(plugin.get_plugin_data_folder(), "copied.db")
    with open(copied, "wb") as databaseFile:
        databaseFile.write(response.get_data())
    with sqlite3.connect(copied) as database:
        rows = database.execute("SELECT fileName FROM pjh_printjobmodel").fetchall()
    assert rows == [("Benchy.gcode",)]


# --- size of uploads


@pytest.mark.parametrize(
    "path, limit",
    [
        ("/importCSV", 100),
        ("/importDatabaseFile", 100),
        ("/importDatabaseDump", 100),
        ("/upload/snapshot/20260131-143000.jpg", 20),
        ("/uploadPrintJobReport/single", None),
        ("/createImportBackup", None),
    ],
)
def test_the_size_an_upload_may_have(plugin, path, limit):
    # OctoPrint puts the plugin's address in front and takes the first match.
    prefix = "/plugin/PrintJobHistoryExtended"
    sizes = [
        size
        for method, route, size in plugin.bodysize_hook([])
        if method == "POST" and re.compile(prefix + route).match(prefix + path)
    ]

    assert sizes[:1] == ([limit * 1024 * 1024] if limit else [])


def test_the_columns_of_a_csv_file_can_be_told_to_the_browser(plugin):
    assert json.loads(json.dumps(plugin.get_template_vars()["csvColumns"]))


def test_half_a_backup_is_no_backup(plugin, store_job):
    store_job()
    manager = plugin._databaseManager
    copy = manager._copySQLiteFile

    def fail_half_way(source, target):
        copy(source, target)
        raise OSError("disk full")

    with mock.patch.object(manager, "_copySQLiteFile", fail_half_way):
        assert manager.createLocalDatabaseBackup()["success"] is False

    folder = os.path.dirname(manager.getDatabaseFileLocation())
    assert [name for name in os.listdir(folder) if "backup" in name] == []
