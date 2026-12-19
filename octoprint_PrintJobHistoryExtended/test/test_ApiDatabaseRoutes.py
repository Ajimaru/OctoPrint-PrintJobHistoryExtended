"""Database, export/import and report routes of the API, against a real plugin."""

# pylint: disable=protected-access,redefined-outer-name

import inspect
import json
import os
import sqlite3
from unittest import mock

import pytest

from octoprint_PrintJobHistoryExtended import PrintJobHistoryExtendedPlugin as Plugin
from octoprint_PrintJobHistoryExtended.common import CSVExportImporter
from octoprint_PrintJobHistoryExtended.common.SettingsKeys import SettingsKeys

API = "octoprint_PrintJobHistoryExtended.api.PrintJobHistoryExtendedAPI"


def call(plugin, handler, *args):
    return inspect.unwrap(getattr(Plugin, handler))(plugin, *args)


def body(response):
    if isinstance(response, tuple):
        response = response[0]
    return json.loads(response.get_data(as_text=True))


def text(response):
    response.direct_passthrough = False
    content = response.get_data(as_text=True)
    response.close()
    return content


def status(response):
    if isinstance(response, tuple):
        return response[1]
    return response.status_code


def sent(plugin):
    return [c.args[1] for c in plugin._plugin_manager.send_plugin_message.call_args_list]


@pytest.fixture
def allowed():
    with mock.patch(API + ".Permissions") as permissions:
        yield permissions


@pytest.mark.parametrize(
    "handler, args",
    [
        ("put_test_database_connection", ()),
        ("get_database_metadata", ()),
        ("post_copy_database", ()),
        ("put_upgrade_database_scheme", ()),
        ("put_create_database_backup", ()),
        ("get_download_database_backup", ("x.db",)),
        ("get_export_database_dump", ()),
        ("get_known_instances", ()),
        ("get_exportPrintJobHistoryData", ("CSV",)),
        ("get_sampleCSV", ()),
        ("post_csvUpload", ()),
        ("get_createSinglePrintJobReport", ("1",)),
        ("get_createMultiPrintJobReport", ()),
        ("post_uploadPrintJobReportTemplate", ("single",)),
        ("get_download_printJobReportTemplate", ("single",)),
    ],
)
def test_routes_refuse_without_permission(
    plugin, request_context, allowed, handler, args
):
    for permission in (
        allowed.SETTINGS,
        allowed.PLUGIN_PRINTJOBHISTORYEXTENDED_VIEW,
        allowed.PLUGIN_PRINTJOBHISTORYEXTENDED_EDIT_JOB,
        allowed.PLUGIN_PRINTJOBHISTORYEXTENDED_DELETE_JOB,
    ):
        permission.can.return_value = False

    with request_context():
        assert status(call(plugin, handler, *args)) == 403


# --- database management ---------------------------------------------------------------


DATABASE_JSON = {
    SettingsKeys.SETTINGS_KEY_DATABASE_USE_EXTERNAL: True,
    SettingsKeys.SETTINGS_KEY_DATABASE_TYPE: "mysql",
    SettingsKeys.SETTINGS_KEY_DATABASE_HOST: "db.local",
    SettingsKeys.SETTINGS_KEY_DATABASE_NAME: "history",
    SettingsKeys.SETTINGS_KEY_DATABASE_USER: "octo",
    SettingsKeys.SETTINGS_KEY_DATABASE_PASSWORD: "pw",
    SettingsKeys.SETTINGS_KEY_DATABASE_PORT: "",
}


def test_connection_test_reports_errors(plugin, request_context, allowed):
    plugin._databaseManager.testDatabaseConnection = mock.Mock(return_value="refused")

    with request_context("PUT", json_body=DATABASE_JSON):
        result = body(call(plugin, "put_test_database_connection"))

    assert result == {"metadata": {"success": False, "errorMessage": "refused"}}
    settings = plugin._databaseManager.testDatabaseConnection.call_args[0][0]
    assert (settings.useExternal, settings.host, settings.port) == (
        True,
        "db.local",
        3306,
    )


def test_connection_test_reports_the_metadata(plugin, request_context, allowed):
    plugin._databaseManager.testDatabaseConnection = mock.Mock(return_value=None)
    plugin._databaseManager.loadDatabaseMetaInformations = mock.Mock(
        return_value={"success": True}
    )

    with request_context(
        "PUT",
        json_body=dict(
            DATABASE_JSON, **{SettingsKeys.SETTINGS_KEY_DATABASE_PORT: "3307"}
        ),
    ):
        result = body(call(plugin, "put_test_database_connection"))

    assert result == {"metadata": {"success": True}}
    assert (
        plugin._databaseManager.loadDatabaseMetaInformations.call_args[0][0].port == 3307
    )


def test_local_metadata_and_scheme_upgrade(plugin, request_context, allowed, store_job):
    store_job()

    with request_context():
        metadata = body(call(plugin, "get_database_metadata"))["metadata"]
    with request_context("PUT"):
        upgrade = body(call(plugin, "put_upgrade_database_scheme"))["metadata"]

    assert metadata["localJobCount"] == 1
    assert metadata["localSchemeVersion"] == upgrade["schemeVersion"]
    assert upgrade["success"] is True


def test_copy_to_external_database(plugin, request_context, allowed):
    plugin._databaseManager.copyPrintJobDataToExternalDatabase = mock.Mock(
        return_value={"success": True, "copiedJobCount": 3}
    )

    with request_context("POST", json_body=DATABASE_JSON):
        result = body(call(plugin, "post_copy_database"))

    assert result == {"metadata": {"success": True, "copiedJobCount": 3}}


def test_backup_and_download_it(plugin, request_context, allowed, store_job):
    store_job()

    with request_context("PUT"):
        backup = body(call(plugin, "put_create_database_backup"))
    with request_context():
        download = call(plugin, "get_download_database_backup", backup["backupFileName"])
        invalid = call(plugin, "get_download_database_backup", "../escape.db")
        missing = call(plugin, "get_download_database_backup", "missing.db")

    assert backup["success"] is True
    assert download.headers["Content-Disposition"].endswith(backup["backupFileName"])
    download.close()
    assert (invalid.status_code, missing.status_code) == (400, 404)


def test_mysql_dump_export(plugin, request_context, allowed):
    plugin._databaseManager.exportMySQLDatabaseDump = mock.Mock(
        side_effect=[{"success": False}, {"success": True, "dump": "CREATE TABLE x;"}]
    )

    with request_context():
        failed = call(plugin, "get_export_database_dump")
        dump = call(plugin, "get_export_database_dump")

    assert failed.status_code == 400
    assert text(dump) == "CREATE TABLE x;"
    assert dump.headers["Content-Disposition"].endswith(".sql")


def test_known_instances(plugin, request_context, allowed, store_job):
    store_job()

    with request_context():
        result = body(call(plugin, "get_known_instances"))

    assert result["currentInstanceName"] == "Workshop"
    assert "Workshop" in result["instanceNames"]


# --- CSV export and import
# ---------------------------------------------------------------


def test_csv_export_variants(plugin, request_context, allowed, store_job):
    first = store_job(fileName="One.gcode", start="10.03.2024 10:00")
    store_job(fileName="Two.gcode", start="11.03.2024 10:00")

    with request_context():
        everything = text(call(plugin, "get_exportPrintJobHistoryData", "CSV"))
    with request_context(query={"databaseIds": str(first)}):
        selected = text(call(plugin, "get_exportPrintJobHistoryData", "CSV"))
    with request_context(query={"instanceName": "Workshop", "filterName": "all"}):
        filtered = text(call(plugin, "get_exportPrintJobHistoryData", "CSV"))
    with request_context():
        unsupported = call(plugin, "get_exportPrintJobHistoryData", "XLS")

    assert "One.gcode" in everything and "Two.gcode" in everything
    assert "One.gcode" in selected and "Two.gcode" not in selected
    assert "Two.gcode" in filtered
    assert unsupported is None


def test_legacy_print_history_export(plugin, request_context, allowed):
    folder = os.path.join(plugin.get_plugin_data_folder(), "..", "printhistory")
    os.makedirs(folder)
    db = sqlite3.connect(os.path.join(folder, "history.db"))
    db.execute(
        "CREATE TABLE print_history(id INTEGER, fileName TEXT, note TEXT, spool TEXT, "
        "filamentVolume REAL, filamentLength REAL, printTime REAL, success INTEGER, "
        "timestamp REAL, user TEXT, parameters TEXT)"
    )
    db.executemany(
        "INSERT INTO print_history VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        [
            (1, "Old.gcode", "n", "Red", 1.0, 1500.0, 3600, 1, 1700000000, "u", "{}"),
            (2, "Broken.gcode", "", None, None, None, 60, 0, 1700003600, "u", "{}"),
        ],
    )
    db.commit()
    db.close()

    with request_context():
        csv = text(call(plugin, "get_exportPrintJobHistoryData", "legacyPrintHistory"))

    assert "Old.gcode" in csv and "Broken.gcode" in csv
    assert "failed" in csv and "success" in csv


def test_sample_csv(plugin, request_context, allowed):
    with request_context():
        response = call(plugin, "get_sampleCSV")

    assert "OllisBenchy.gcode" in text(response)
    assert "SAMPLE" in response.headers["Content-Disposition"]


class RecordingThread:
    created = []

    def __init__(self, target, args):
        self.target, self.args = target, args
        self.daemon = False
        RecordingThread.created.append(self)

    def start(self):
        pass


def test_csv_upload_starts_the_import(plugin, request_context, allowed, tmp_path):
    upload = tmp_path / "jobs.csv"
    upload.write_text("x")
    RecordingThread.created = []

    with request_context("POST"):
        refused = call(plugin, "post_csvUpload")
    with (
        request_context(
            "POST", data={"file.path": str(upload), "importCSVMode": "append"}
        ),
        mock.patch(API + ".threading.Thread", RecordingThread),
    ):
        started = body(call(plugin, "post_csvUpload"))

    assert refused.status_code == 400
    assert started == {"started": True}
    (thread,) = RecordingThread.created
    assert thread.target == plugin._processCSVUploadAsync
    assert thread.args[1] == "append"
    os.remove(thread.args[0])


def export_csv(plugin, path):
    jobs = plugin._databaseManager.loadAllPrintJobs()
    with open(path, "w", encoding="utf-8") as csvFile:
        csvFile.write("".join(CSVExportImporter.transform2CSV(jobs)))


def run_import(plugin, path, mode):
    plugin._processCSVUploadAsync(
        str(path),
        mode,
        plugin._databaseManager,
        plugin._cameraManager,
        plugin.get_plugin_data_folder(),
        plugin._sendCSVUploadStatusToClient,
        plugin._logger,
    )
    return sent(plugin)[-1]


@pytest.mark.parametrize(
    "mode, expected_jobs, wording",
    [
        (SettingsKeys.KEY_IMPORTCSV_MODE_APPEND, 4, "append"),
        (SettingsKeys.KEY_IMPORTCSV_MODE_REPLACE, 2, "fully replaced"),
    ],
)
def test_csv_round_trip_import(plugin, store_job, tmp_path, mode, expected_jobs, wording):
    # a job with the bed temperature only, and one with two tools
    store_job(
        fileName="One.gcode", start="10.03.2024 10:00", temperatures=(("bed", 60.0),)
    )
    store_job(
        fileName="Two.gcode",
        start="11.03.2024 10:00",
        temperatures=(("bed", 55.0), ("tool0", 210.0), ("tool1", 205.0)),
    )
    path = tmp_path / "export.csv"
    export_csv(plugin, path)

    status_message = run_import(plugin, path, mode)

    assert status_message["importStatus"] == "finished"
    assert wording in status_message["successMessages"]
    assert status_message["errorCollection"] == []
    allJobs = plugin._databaseManager.loadAllPrintJobs()
    assert len(allJobs) == expected_jobs
    assert os.path.exists(status_message["backupFilePath"])
    temperatures = {
        (
            job.fileName,
            tuple(
                (t.sensorName, float(t.sensorValue)) for t in job.getTemperatureModels()
            ),
        )
        for job in allJobs
    }
    assert temperatures == {
        ("One.gcode", (("bed", 60.0),)),
        ("Two.gcode", (("bed", 55.0), ("tool0", 210.0), ("tool1", 205.0))),
    }


def test_csv_import_without_rows(plugin, store_job, tmp_path):
    store_job()
    path = tmp_path / "export.csv"
    export_csv(plugin, path)
    with open(path, encoding="utf-8") as csvFile:
        header = csvFile.readline()
    path.write_text(header, encoding="utf-8")

    status_message = run_import(plugin, path, SettingsKeys.KEY_IMPORTCSV_MODE_APPEND)

    assert status_message["errorCollection"] == ["Nothing to import!"]


def test_csv_import_stops_on_parse_errors(plugin, tmp_path):
    path = tmp_path / "broken.csv"
    path.write_text('"Something","Else"\n"1","2"\n', encoding="utf-8")

    status_message = run_import(plugin, path, SettingsKeys.KEY_IMPORTCSV_MODE_APPEND)

    assert status_message["successMessages"].startswith(
        "Some error(s) occurs during parsing"
    )
    assert status_message["errorCollection"]
    assert plugin._databaseManager.loadAllPrintJobs() == []


# --- reports and report templates
# ----------------------------------------------------------


def test_single_report(plugin, request_context, allowed, store_job):
    databaseId = store_job(fileName="Report.gcode")

    with request_context():
        report = text(call(plugin, "get_createSinglePrintJobReport", str(databaseId)))
        sample = text(call(plugin, "get_createSinglePrintJobReport", "sample"))
        missing = body(call(plugin, "get_createSinglePrintJobReport", "999"))

    assert "Report.gcode" in report
    assert "OllisBenchy.gcode" in sample
    assert missing is None
    assert sent(plugin)[-1]["action"] == "errorPopUp"


def test_multi_report(plugin, request_context, allowed, store_job):
    first = store_job(fileName="First.gcode", start="10.03.2024 10:00")
    store_job(fileName="Second.gcode", start="11.03.2024 10:00")

    with request_context(query={"sample": "1"}):
        sample = text(call(plugin, "get_createMultiPrintJobReport"))
    with request_context(query={"databaseIds": str(first)}):
        selected = text(call(plugin, "get_createMultiPrintJobReport"))
    with request_context(
        query={
            "sortColumn": "printStartDateTime",
            "sortOrder": "asc",
            "filterName": "all",
            "startDate": "",
            "endDate": "",
        }
    ):
        everything = text(call(plugin, "get_createMultiPrintJobReport"))
    with request_context(query={"databaseIds": "999"}):
        nothing = body(call(plugin, "get_createMultiPrintJobReport"))

    assert "MyThirdBenchy.gcode" in sample
    assert "First.gcode" in selected and "Second.gcode" not in selected
    assert "First.gcode" in everything and "Second.gcode" in everything
    assert nothing is None


@pytest.mark.parametrize(
    "reportType, key",
    [
        ("single", SettingsKeys.SETTINGS_KEY_SINGLE_PRINTJOB_REPORT_TEMPLATENAME),
        ("multi", SettingsKeys.SETTINGS_KEY_MULTI_PRINTJOB_REPORT_TEMPLATENAME),
    ],
)
def test_custom_report_template(
    plugin, request_context, allowed, tmp_path, reportType, key
):
    upload = tmp_path / "template.jinja2"
    upload.write_text("<h1>{{ reportCreationTime }} custom {{ hallo }}</h1>")

    with request_context("POST", data={"file.path": str(upload)}):
        result = body(call(plugin, "post_uploadPrintJobReportTemplate", reportType))
    with request_context():
        downloaded = text(call(plugin, "get_download_printJobReportTemplate", reportType))

    assert result["result"] is True
    assert plugin._settings.get([key]) == result["printJobTemplateName"]
    assert "custom {{ hallo }}" in downloaded


def test_report_template_upload_failure(plugin, request_context, allowed, tmp_path):
    upload = tmp_path / "template.jinja2"
    upload.write_text("x")

    with (
        request_context("POST", data={"file.path": str(upload)}),
        mock.patch(API + ".shutil.move", side_effect=OSError("read-only")),
    ):
        result = body(call(plugin, "post_uploadPrintJobReportTemplate", "single"))

    assert result["result"] is False
    assert sent(plugin)[-1]["title"] == "Could not upload Report Template"


def test_report_template_without_upload(plugin, request_context, allowed):
    with request_context("POST"):
        result = body(call(plugin, "post_uploadPrintJobReportTemplate", "single"))

    assert result == {"printJobTemplateName": "unknown", "result": True}


def test_missing_custom_template_falls_back_to_a_hint(plugin, request_context, allowed):
    plugin._settings.set(
        [SettingsKeys.SETTINGS_KEY_SINGLE_PRINTJOB_REPORT_TEMPLATENAME], "gone.jinja2"
    )

    with request_context():
        content = text(call(plugin, "get_download_printJobReportTemplate", "single"))

    assert "Something was wrong" in content


# --- statistic
# -----------------------------------------------------------------------------

STATISTIC_QUERY = {"filterName": "all", "startDate": "", "endDate": ""}


def test_statistic_without_jobs(plugin):
    statistic = plugin._databaseManager.calculatePrintJobsStatisticByQuery(
        STATISTIC_QUERY
    )

    assert statistic["printJobCount"] == 0
    assert statistic["fromToDate"] == ""


def test_statistic_counts_a_job_without_duration_as_zero(plugin, store_job):
    store_job(start="10.03.2024 10:00", end="10.03.2024 11:00")
    databaseId = store_job(fileName="NoDuration.gcode", start="11.03.2024 10:00")
    job = plugin._databaseManager.loadPrintJob(databaseId)
    job.duration = None
    plugin._databaseManager.updatePrintJob(job)

    statistic = plugin._databaseManager.calculatePrintJobsStatisticByQuery(
        STATISTIC_QUERY
    )

    assert statistic["printJobCount"] == 2
    assert statistic["duration"] == "1h0m0s"
