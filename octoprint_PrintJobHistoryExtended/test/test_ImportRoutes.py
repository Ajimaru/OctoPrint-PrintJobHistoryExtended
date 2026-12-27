"""The import routes: when they refuse, what they answer, the backup before an import and
the pictures of the print jobs a Replace deletes."""

# pylint: disable=protected-access,redefined-outer-name

import inspect
import json
import os
import re
import sqlite3
import zipfile
from datetime import datetime
from unittest import mock

import pytest

from octoprint_PrintJobHistoryExtended import PrintJobHistoryExtendedPlugin as Plugin
from octoprint_PrintJobHistoryExtended.CameraManager import CameraManager
from octoprint_PrintJobHistoryExtended.common import CSVExportImporter
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel

API = "octoprint_PrintJobHistoryExtended.api.PrintJobHistoryExtendedAPI"
NOW = r"\d{8}-\d{4}"
PRINTING = "Import is not possible while the printer is printing or paused."
IMPORT_ROUTES = ["post_csvUpload", "post_import_database_file", "post_import_dump"]
COUNTS = [
    "importedPrintJobCount",
    "skippedExistingCount",
    "skippedOtherInstanceCount",
]
START = datetime(2024, 3, 12, 14, 45, 33)


@pytest.fixture
def call(plugin, request_context):
    """Call the handler of a route as an administrator."""

    def run(handler, method="POST", **fields):
        with (
            mock.patch(API + ".Permissions"),
            request_context(method, data=fields or None),
        ):
            return inspect.unwrap(getattr(Plugin, handler))(plugin)

    return run


@pytest.fixture
def in_external(plugin):
    """Let the plugin believe an external database is in use."""
    settings = plugin._databaseManager._databaseSettings
    settings.useExternal, settings.type = True, "mysql"


def body(response):
    return json.loads(response.get_data(as_text=True))


def answer(response):
    return response.status_code, response.get_data(as_text=True)


def make_job(fileName, start=START, instanceName=None):
    return PrintJobModel(
        fileName=fileName,
        printStartDateTime=start,
        printStatusResult="success",
        instanceName=instanceName,
        duration=60,
    )


def store(plugin, *jobs):
    for job in jobs:
        assert plugin._databaseManager.insertPrintJob(job)


def file_names(plugin):
    return sorted(job.fileName for job in plugin._databaseManager.loadAllPrintJobs())


def write_csv(path, *jobs):
    path.write_text("".join(CSVExportImporter.transform2CSV(jobs)), encoding="utf-8")
    return str(path)


def messages(plugin):
    """What the import told the browser so far."""
    calls = plugin._plugin_manager.send_plugin_message.call_args_list
    return [c.args[1] for c in calls if c.args[1]["action"] == "csvImportStatus"]


@pytest.fixture
def import_csv(plugin):
    """Import a CSV file as the thread of the route does; returns the last message."""

    def run(path, mode):
        plugin._processCSVUploadAsync(
            path,
            mode,
            plugin._databaseManager,
            plugin._cameraManager,
            plugin.get_plugin_data_folder(),
            plugin._sendCSVUploadStatusToClient,
            plugin._logger,
        )
        return messages(plugin)[-1]

    return run


# --- refusals


@pytest.mark.parametrize("handler", IMPORT_ROUTES + ["put_create_import_backup"])
@pytest.mark.parametrize(
    "state",
    [
        "is_printing",
        "is_paused",
        "is_pausing",
        "is_resuming",
        "is_cancelling",
        "is_finishing",
    ],
)
def test_nothing_is_imported_during_a_print(plugin, call, handler, state):
    getattr(plugin._printer, state).return_value = True

    assert answer(call(handler)) == (409, PRINTING)


@pytest.mark.parametrize("handler", IMPORT_ROUTES + ["put_create_import_backup"])
def test_imports_need_the_settings_permission(plugin, request_context, handler):
    with mock.patch(API + ".Permissions") as permissions, request_context("POST"):
        permissions.SETTINGS.can.return_value = False
        response = inspect.unwrap(getattr(Plugin, handler))(plugin)

    assert response == ("Insufficient rights", 403)


@pytest.mark.parametrize(
    "handler, field",
    [
        ("post_csvUpload", "importCSVMode"),
        ("post_import_database_file", "importMode"),
        ("post_import_dump", "importMode"),
    ],
)
def test_an_import_needs_a_file_and_a_mode(plugin, call, tmp_path, handler, field):
    if handler == "post_import_dump":
        plugin._databaseManager._databaseSettings.useExternal = True
        plugin._databaseManager._databaseSettings.type = "mysql"
    upload = tmp_path / "upload"
    upload.write_text("x")
    data = {"file.path": str(upload)}

    with mock.patch(API + ".threading.Thread") as thread:
        assert answer(call(handler, **{field: "append"})) == (
            400,
            "Invalid request, no file provided",
        )
        assert answer(call(handler, **data)) == (400, "Invalid import mode")
        assert answer(call(handler, **data, **{field: "merge"})) == (
            400,
            "Invalid import mode",
        )
    assert not thread.called


def test_a_dump_that_is_not_utf8_is_refused(call, in_external, tmp_path):
    upload = tmp_path / "dump.sql"
    upload.write_bytes("-- Käse".encode("latin-1"))

    response = call(
        "post_import_dump", **{"file.path": str(upload), "importMode": "append"}
    )

    assert answer(response) == (400, "The file is not UTF-8 encoded.")


# --- backup before an import


def test_the_local_database_is_saved_before_an_import(plugin, call):
    store(plugin, make_job("One.gcode"))

    result = body(call("put_create_import_backup", "PUT"))

    folder = plugin.get_plugin_data_folder()
    assert re.fullmatch(
        r"printJobHistoryExtended-backup-V\d+-" + NOW + r"\.db",
        result["mandatoryBackupFile"],
    )
    with sqlite3.connect(os.path.join(folder, result["mandatoryBackupFile"])) as backup:
        rows = backup.execute("SELECT fileName FROM pjh_printjobmodel").fetchall()
    assert rows == [("One.gcode",)]
    (csvFile,) = result["optionalBackupFiles"]
    assert re.fullmatch(
        "PrintJobHistoryExtended-backup-before-import-" + NOW + r"\.csv", csvFile
    )
    errors = []
    jobs = CSVExportImporter.parseCSV(
        os.path.join(folder, csvFile), lambda line: None, errors, plugin._logger
    )
    assert ([job.fileName for job in jobs], errors) == (["One.gcode"], [])


def test_the_external_database_is_saved_as_a_dump(plugin, call, in_external):
    plugin._databaseManager.exportMySQLDatabaseDump = mock.Mock(
        return_value={"success": True, "dump": "-- Käse\n", "errorMessage": None}
    )

    results = [body(call("put_create_import_backup", "PUT")) for _ in range(2)]

    names = [result["mandatoryBackupFile"] for result in results]
    assert re.fullmatch(
        "PrintJobHistoryExtended-backup-before-import-" + NOW + r"\.sql", names[0]
    )
    # The first one stays, whatever happened since.
    assert names[0] != names[1]
    for name in names:
        with open(
            os.path.join(plugin.get_plugin_data_folder(), name), encoding="utf-8"
        ) as backup:
            assert backup.read() == "-- Käse\n"


def test_an_import_goes_on_without_the_csv_backup(plugin, call):
    failure = ValueError("no such column")
    with mock.patch.object(
        plugin._databaseManager, "loadAllPrintJobs", side_effect=failure
    ):
        result = body(call("put_create_import_backup", "PUT"))

    assert result["mandatoryBackupFile"]
    assert result["optionalBackupFiles"] == []


def test_a_backup_that_fails_is_told_without_details(plugin, call):
    failure = OSError("/home/pi is full")
    with mock.patch.object(
        plugin._databaseManager, "backupDatabaseFile", side_effect=failure
    ):
        local = call("put_create_import_backup", "PUT")
    plugin._databaseManager._databaseSettings.useExternal = True
    external = call("put_create_import_backup", "PUT")

    message = "Could not create the backup before the import."
    assert answer(local) == answer(external) == (400, message)


# --- answers


def test_a_database_file_is_imported(plugin, call, tmp_path):
    store(plugin, make_job("One.gcode"))
    upload = tmp_path / "upload.db"
    upload.write_bytes(plugin._databaseManager.readLocalDatabaseSnapshot())
    store(plugin, make_job("Two.gcode"))
    data = {"file.path": str(upload)}

    appended = body(call("post_import_database_file", importMode="append", **data))
    replaced = body(call("post_import_database_file", importMode="replace", **data))

    assert appended.pop("metadata")["localJobCount"] == 2
    assert appended == dict(zip(COUNTS, (0, 1, 0)), success=True, errorMessage=None)
    assert replaced.pop("metadata")["localJobCount"] == 1
    assert replaced == dict(zip(COUNTS, (1, 0, 0)), success=True, errorMessage=None)
    assert file_names(plugin) == ["One.gcode"]


def test_a_dump_is_handed_over_as_it_is(plugin, call, in_external, tmp_path):
    upload = tmp_path / "dump.sql"
    upload.write_text("-- a\u2028b\nKäse", encoding="utf-8")
    result = dict(zip(COUNTS, (0, 0, 0)), success=False, errorMessage="No.")
    manager = plugin._databaseManager
    manager.importMySQLDatabaseDump = mock.Mock(return_value=result)
    manager.loadDatabaseMetaInformations = mock.Mock(return_value={"success": True})

    response = call(
        "post_import_dump", **{"file.path": str(upload), "importMode": "append"}
    )

    assert body(response) == dict(result, metadata={"success": True})
    manager.importMySQLDatabaseDump.assert_called_once_with("-- a\u2028b\nKäse", "append")


def test_the_browser_is_told_the_counts_of_a_csv_import(plugin, import_csv, tmp_path):
    store(plugin, make_job("One.gcode"))
    path = write_csv(tmp_path / "jobs.csv", make_job("One.gcode"), make_job("Two.gcode"))

    last = import_csv(path, "append")

    assert file_names(plugin) == ["One.gcode", "Two.gcode"]
    assert last["importStatus"] == "finished"
    assert [last[name] for name in COUNTS] == [1, 1, 0]
    assert os.path.isfile(last["backupFilePath"])
    # No picture was touched.
    assert last["backupSnapshotFilePath"] == ""
    running = messages(plugin)[:-1]
    assert running
    for message in running:
        assert message["importStatus"] == "running"
        assert [message[name] for name in COUNTS] == [0, 0, 0]
    for message in messages(plugin):
        assert message["importMode"] == "append"
        assert message["successMessages"] == ""
        assert message["errorCollection"] == []


def test_every_wrong_row_is_told(plugin, import_csv, tmp_path):
    store(plugin, make_job("One.gcode"))
    path = write_csv(tmp_path / "jobs.csv", *[make_job("Two.gcode")] * 2)
    with open(path, encoding="utf-8") as csvFile:
        text = csvFile.read()
    (tmp_path / "jobs.csv").write_text(text.replace('"1m0s"', '"soon"'))

    last = import_csv(path, "replace")

    assert last["importStatus"] == "finished"
    assert [error[:4] for error in last["errorCollection"]] == ["[2] ", "[3] "]
    assert [last[name] for name in COUNTS] == [0, 0, 0]
    assert file_names(plugin) == ["One.gcode"]


def test_an_import_always_comes_to_an_end(plugin, import_csv, tmp_path):
    store(plugin, make_job("One.gcode"))
    path = write_csv(tmp_path / "jobs.csv", make_job("Two.gcode"))
    failure = OSError("/home/pi is full")
    with mock.patch.object(
        plugin._databaseManager, "backupDatabaseFile", side_effect=failure
    ):
        last = import_csv(path, "replace")

    assert last["importStatus"] == "finished"
    assert last["errorCollection"] == [
        "The import failed, nothing was changed. See octoprint.log for details."
    ]
    assert file_names(plugin) == ["One.gcode"]


# --- pictures


def picture(plugin, start):
    """Path of the picture of a print job."""
    return os.path.join(
        plugin._cameraManager.getSnapshotFileLocation(),
        CameraManager.buildSnapshotFilename(start) + ".png",
    )


@pytest.fixture
def pictures(plugin):
    """Pictures of a job the file has too, one it has not, and one without a job."""
    paths = {}
    for name, day in (("kept", 1), ("gone", 2), ("other", 3)):
        paths[name] = picture(plugin, START.replace(day=day))
        with open(paths[name], "w") as image:
            image.write(name)
    store(plugin, make_job("Kept.gcode", START.replace(day=1)))
    store(plugin, make_job("Gone.gcode", START.replace(day=2)))
    return paths


def existing(paths):
    return sorted(name for name, path in paths.items() if os.path.exists(path))


def test_replace_deletes_only_the_pictures_of_jobs_that_are_gone(
    plugin, pictures, import_csv, tmp_path
):
    path = write_csv(tmp_path / "jobs.csv", make_job("Kept.gcode", START.replace(day=1)))

    last = import_csv(path, "replace")

    assert last["errorCollection"] == []
    assert existing(pictures) == ["kept", "other"]
    with zipfile.ZipFile(last["backupSnapshotFilePath"]) as backup:
        assert sorted(backup.namelist()) == sorted(
            map(os.path.basename, pictures.values())
        )


def test_pictures_are_deleted_after_a_database_file_too(plugin, pictures, call, tmp_path):
    upload = tmp_path / "upload.db"
    snapshot = plugin._databaseManager.readLocalDatabaseSnapshot()
    upload.write_bytes(snapshot)
    with sqlite3.connect(upload) as database:
        database.execute("DELETE FROM pjh_printjobmodel WHERE fileName = 'Gone.gcode'")

    result = body(
        call(
            "post_import_database_file",
            **{"file.path": str(upload), "importMode": "replace"},
        )
    )

    assert result["success"] is True
    assert existing(pictures) == ["kept", "other"]


@pytest.mark.parametrize("mode", ["append", "replace"])
def test_pictures_stay_unless_a_replace_went_well(
    plugin, pictures, import_csv, tmp_path, mode
):
    path = write_csv(tmp_path / "jobs.csv", make_job("New.gcode"))
    manager = plugin._databaseManager
    lock = manager._copyDatabaseLock if mode == "replace" else mock.MagicMock()
    with lock:
        last = import_csv(path, mode)

    assert bool(last["errorCollection"]) == (mode == "replace")
    assert existing(pictures) == ["gone", "kept", "other"]
    assert last["backupSnapshotFilePath"] == ""


def test_pictures_stay_when_they_cannot_be_saved(plugin, pictures, import_csv, tmp_path):
    path = write_csv(tmp_path / "jobs.csv", make_job("New.gcode"))
    with mock.patch.object(
        plugin._cameraManager, "backupAllSnapshots", side_effect=OSError("disk full")
    ):
        last = import_csv(path, "replace")

    assert (last["errorCollection"], last["importedPrintJobCount"]) == ([], 1)
    assert file_names(plugin) == ["New.gcode"]
    assert existing(pictures) == ["gone", "kept", "other"]


def test_the_pictures_saved_before_are_not_overwritten(plugin, pictures):
    folder = plugin.get_plugin_data_folder()

    first = plugin._cameraManager.backupAllSnapshots(folder)
    second = plugin._cameraManager.backupAllSnapshots(folder)

    assert first != second
    assert zipfile.is_zipfile(first) and zipfile.is_zipfile(second)
