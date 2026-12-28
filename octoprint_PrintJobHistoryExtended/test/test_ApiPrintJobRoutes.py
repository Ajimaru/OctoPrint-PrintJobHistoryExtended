"""Print job routes of the API, run against a real plugin and database."""

# pylint: disable=protected-access,redefined-outer-name

import inspect
import json
import os
from datetime import datetime
from unittest import mock

import pytest
from peewee import OperationalError
from werkzeug.exceptions import HTTPException

from octoprint_PrintJobHistoryExtended import PrintJobHistoryExtendedPlugin as Plugin
from octoprint_PrintJobHistoryExtended.CameraManager import CameraManager
from octoprint_PrintJobHistoryExtended.common.SettingsKeys import SettingsKeys
from octoprint_PrintJobHistoryExtended.models.FilamentModel import FilamentModel
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel

API = "octoprint_PrintJobHistoryExtended.api.PrintJobHistoryExtendedAPI"


def call(plugin, handler, *args):
    return inspect.unwrap(getattr(Plugin, handler))(plugin, *args)


def body(response):
    if isinstance(response, tuple):
        response = response[0]
    return json.loads(response.get_data(as_text=True))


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


def deny_everything(permissions):
    for name in (
        "SETTINGS",
        "PLUGIN_PRINTJOBHISTORYEXTENDED_VIEW",
        "PLUGIN_PRINTJOBHISTORYEXTENDED_EDIT_JOB",
        "PLUGIN_PRINTJOBHISTORYEXTENDED_DELETE_JOB",
    ):
        getattr(permissions, name).can.return_value = False


@pytest.mark.parametrize(
    "handler, args, method",
    [
        ("put_confirmMessageDialog", (), "PUT"),
        ("put_confirmPrintJobDialog", (), "PUT"),
        ("put_pluginDependencyCheck", (), "PUT"),
        ("get_statisticByQuery", (), "GET"),
        ("get_compareSlicerSettings", (), "GET"),
        ("get_printjobhistoryextendedByQuery", (), "GET"),
        ("get_printCalendar", (), "GET"),
        ("get_printJob", (1,), "GET"),
        ("get_printjob_reprintable", (1,), "GET"),
        ("put_select_printjob", (1,), "PUT"),
        ("delete_printjob", (1,), "DELETE"),
        ("put_printjob", ("1",), "PUT"),
        ("put_forceCloseEditDialog", (), "PUT"),
        ("get_snapshot", ("x",), "GET"),
        ("put_snapshot", ("x",), "PUT"),
        ("post_snapshot", ("x",), "POST"),
        ("delete_snapshot", ("x",), "DELETE"),
        ("get_download_database", (), "GET"),
        ("delete_database", ("internal",), "POST"),
        ("delete_database", ("external",), "POST"),
    ],
)
def test_routes_refuse_without_permission(
    plugin, request_context, allowed, handler, args, method
):
    deny_everything(allowed)

    with request_context(method):
        response = call(plugin, handler, *args)

    assert status(response) == 403


def test_viewers_with_only_a_write_permission_may_read(plugin, request_context, allowed):
    deny_everything(allowed)
    allowed.PLUGIN_PRINTJOBHISTORYEXTENDED_DELETE_JOB.can.return_value = True

    query = {
        "from": 0,
        "to": 10,
        "sortColumn": "printStartDateTime",
        "sortOrder": "desc",
        "filterName": "all",
        "startDate": "",
        "endDate": "",
    }
    with request_context(query=query):
        response = call(plugin, "get_printjobhistoryextendedByQuery")

    assert status(response) == 200


def test_confirm_dialogs_and_dependency_check(plugin, request_context, allowed):
    plugin._settings.set([SettingsKeys.SETTINGS_KEY_MESSAGE_CONFIRM_DATA], {"a": 1})
    plugin._pendingDialogStore.set(7)

    with request_context("PUT"):
        call(plugin, "put_confirmMessageDialog")
        call(plugin, "put_confirmPrintJobDialog")
        call(plugin, "put_pluginDependencyCheck")

    assert plugin._settings.get([SettingsKeys.SETTINGS_KEY_MESSAGE_CONFIRM_DATA]) is None
    assert plugin._pendingDialogStore.get() is None
    assert (
        plugin._settings.get([SettingsKeys.SETTINGS_KEY_PLUGIN_DEPENDENCY_CHECK]) is False
    )


def test_query_returns_the_page_and_the_total(
    plugin, request_context, allowed, store_job
):
    store_job(fileName="Rocket.gcode", start="10.03.2024 10:00", end="10.03.2024 11:00")
    store_job(fileName="Benchy.gcode", start="11.03.2024 10:00", end="11.03.2024 10:30")

    query = {
        "from": 0,
        "to": 1,
        "sortColumn": "printStartDateTime",
        "sortOrder": "desc",
        "filterName": "all",
        "startDate": "",
        "endDate": "",
    }
    with request_context(query=query):
        result = body(call(plugin, "get_printjobhistoryextendedByQuery"))

    assert result["totalItemCount"] == 2
    assert [job["fileName"] for job in result["allPrintJobs"]] == ["Benchy.gcode"]


def test_statistic_by_query(plugin, request_context, allowed, store_job):
    store_job(status="success")
    store_job(
        fileName="Fail.gcode",
        start="13.03.2024 10:00",
        end="13.03.2024 10:10",
        status="failed",
    )

    with request_context(query={"filterName": "all", "startDate": "", "endDate": ""}):
        result = body(call(plugin, "get_statisticByQuery"))

    assert result["printJobCount"] == 2
    assert result["fromToDate"] == "12.03.2024 14:45 - 13.03.2024 10:10"
    assert "success" in result["printStatus"] and "failed" in result["printStatus"]
    assert result["material"].startswith("PLA")


def test_compare_slicer_settings(plugin, request_context, allowed, store_job):
    first, second = (
        store_job(),
        store_job(fileName="Other.gcode", start="14.03.2024 10:00"),
    )
    for databaseId, temperature in ((first, 200), (second, 215)):
        job = plugin._databaseManager.loadPrintJob(databaseId)
        job.slicerSettingsAsText = (
            "; layer_height = 0.2\n; temperature = %d\n" % temperature
        )
        plugin._databaseManager.updatePrintJob(job)

    with request_context(query={"databaseIds": "%d,%d" % (first, second)}):
        result = json.loads(body(call(plugin, "get_compareSlicerSettings")))

    assert result["allKeys"] == ["layer_height", "temperature"]
    assert {job["databaseId"] for job in result["slicerSettingsJobList"]} == {
        first,
        second,
    }
    differs = {
        job["databaseId"]: job["keyValuesSettings"]["temperature"]
        for job in result["slicerSettingsJobList"]
    }
    assert {d["value"] for d in differs.values()} == {"200", "215"}


def test_compare_without_selection_returns_nothing(plugin, request_context, allowed):
    with request_context():
        assert status(call(plugin, "get_compareSlicerSettings")) == 200


def test_print_calendar(plugin, request_context, allowed, store_job):
    store_job(start="12.03.2024 14:45", end="12.03.2024 16:15")

    with request_context(query={"startDay": "2024-03-01", "endDay": "2024-03-31"}):
        jobs = body(call(plugin, "get_printCalendar"))
    with request_context(
        query={"mode": "days", "startDay": "2024-01-01", "endDay": "2024-12-31"}
    ):
        days = body(call(plugin, "get_printCalendar"))

    assert [job["fileName"] for job in jobs["jobs"]] == ["Benchy.gcode"]
    assert "jobs" not in days
    assert days["totals"] == jobs["totals"]


@pytest.mark.parametrize(
    "query",
    [
        {"mode": "weeks", "startDay": "2024-03-01", "endDay": "2024-03-02"},
        {"startDay": "yesterday", "endDay": "2024-03-02"},
        {"startDay": "2024-03-02", "endDay": "2024-03-01"},
        {"startDay": "2024-01-01", "endDay": "2024-12-31"},
    ],
)
def test_print_calendar_rejects_bad_ranges(plugin, request_context, allowed, query):
    with request_context(query=query):
        assert status(call(plugin, "get_printCalendar")) == 400


def test_load_single_job(plugin, request_context, allowed, store_job):
    databaseId = store_job()

    with request_context():
        job = body(call(plugin, "get_printJob", databaseId))
        missing = call(plugin, "get_printJob", databaseId + 100)

    assert job["databaseId"] == databaseId
    assert job["fileName"] == "Benchy.gcode"
    assert status(missing) == 404


def test_reprintable_answers(plugin, request_context, allowed, store_job):
    databaseId = store_job()
    plugin._resolvePrintJobFile = mock.Mock(
        side_effect=[
            {
                "isRePrintable": True,
                "fullFileLocation": "/files/Benchy.gcode",
                "notReprintableReason": "",
            },
            RuntimeError("storage gone"),
        ]
    )

    with request_context():
        ok = body(call(plugin, "get_printjob_reprintable", databaseId))
        broken = body(call(plugin, "get_printjob_reprintable", databaseId))
        missing = body(call(plugin, "get_printjob_reprintable", databaseId + 100))

    assert ok["isRePrintable"] is True
    assert broken == {
        "databaseId": databaseId,
        "isRePrintable": False,
        "fullFileLocation": "",
        "notReprintableReason": "unresolvable",
    }
    assert missing["notReprintableReason"] == "missing"


def test_select_job_for_printing(plugin, request_context, allowed, store_job):
    databaseId = store_job()
    plugin._resolvePrintJobFile = mock.Mock(
        return_value={
            "isRePrintable": True,
            "fullFileLocation": "/files/Benchy.gcode",
            "notReprintableReason": "",
            "storagePath": "Benchy.gcode",
        }
    )

    user = mock.Mock(get_name=mock.Mock(return_value="tester"))
    with request_context("PUT"), mock.patch(API + ".current_user", new=user):
        result = body(call(plugin, "put_select_printjob", databaseId))

    assert result == {"databaseId": databaseId, "storagePath": "Benchy.gcode"}
    plugin._file_manager.create_job.assert_called_once()
    plugin._printer.set_job.assert_called_once_with(
        plugin._file_manager.create_job.return_value
    )


@pytest.mark.parametrize(
    "resolution, reason, code",
    [
        (RuntimeError("io"), "unresolvable", 409),
        (
            {
                "isRePrintable": False,
                "notReprintableReason": "placeholder",
                "fullFileLocation": "",
            },
            "placeholder",
            409,
        ),
        (
            {
                "isRePrintable": False,
                "notReprintableReason": "unresolvable",
                "fullFileLocation": "x",
            },
            "unresolvable",
            409,
        ),
        (
            {
                "isRePrintable": False,
                "notReprintableReason": "notFound",
                "fullFileLocation": "/gone",
            },
            "notFound",
            409,
        ),
    ],
)
def test_select_job_failures(
    plugin, request_context, allowed, store_job, resolution, reason, code
):
    databaseId = store_job()
    plugin._resolvePrintJobFile = mock.Mock(side_effect=[resolution])

    with request_context("PUT"):
        response = call(plugin, "put_select_printjob", databaseId)

    assert status(response) == code
    assert body(response)["reason"] == reason
    assert sent(plugin)[-1]["action"] == "errorPopUp"


def test_select_job_when_the_printer_refuses(plugin, request_context, allowed, store_job):
    databaseId = store_job()
    plugin._resolvePrintJobFile = mock.Mock(
        return_value={
            "isRePrintable": True,
            "fullFileLocation": "",
            "notReprintableReason": "",
            "storagePath": "x",
        }
    )
    plugin._file_manager.create_job.side_effect = RuntimeError("connector says no")

    user = mock.Mock(get_name=mock.Mock(return_value="tester"))
    with request_context("PUT"), mock.patch(API + ".current_user", new=user):
        response = call(plugin, "put_select_printjob", databaseId)

    assert (status(response), body(response)["reason"]) == (409, "selectFailed")


def test_select_deleted_job(plugin, request_context, allowed):
    with request_context("PUT"):
        response = call(plugin, "put_select_printjob", 999)

    assert (status(response), body(response)["reason"]) == (404, "missing")


def test_delete_one_and_several_jobs(plugin, request_context, allowed, store_job):
    first = store_job()
    second = store_job(fileName="b.gcode", start="15.03.2024 10:00")
    third = store_job(fileName="c.gcode", start="16.03.2024 10:00")

    with request_context("DELETE"):
        call(plugin, "delete_printjob", first)
    with request_context("DELETE", query={"databaseIds": "%d,%d,999" % (second, third)}):
        call(plugin, "delete_printjob", 0)

    assert plugin._databaseManager.loadAllPrintJobs() == []


def test_the_image_stays_with_a_job_that_could_not_be_deleted(
    plugin, request_context, allowed, store_job, fail
):
    images = {}
    for day in ("12", "13"):
        start = day + ".03.2024 10:00"
        image = CameraManager.buildSnapshotFilename(datetime(2024, 3, int(day), 10))
        images[store_job(start=start)] = image
        path = plugin._cameraManager.buildSnapshotFilenameLocation(image, False)
        with open(path, "wb") as file:
            file.write(b"png")

    query = {"databaseIds": ",".join(map(str, images))}
    # 1205 is not repeated, so the first of the two jobs stays.
    with fail(PrintJobModel, "delete", 1205), request_context("DELETE", query=query):
        answer = call(plugin, "delete_printjob", 0)

    # The table is only loaded again on success, and one job is gone.
    assert status(answer) == 200
    (job,) = plugin._databaseManager.loadAllPrintJobs()
    present = {
        databaseId
        for databaseId, image in images.items()
        if plugin._cameraManager.isSnapshotPresent(image)
    }
    assert present == {job.databaseId}
    assert [message["action"] for message in sent(plugin)] == ["errorPopUp"]


def edit(**values):
    data = {
        "userName": "tester",
        "fileName": "Edited.gcode",
        "printStartDateTimeFormatted": "12.03.2024 14:45",
        "printEndDateTimeFormatted": "12.03.2024 16:15",
        "duration": 5400,
        "printStatusResult": "success",
        "noteText": "changed",
        "noteDeltaFormat": {"ops": []},
        "noteHtml": "<p>changed<script>alert(1)</script></p>",
        "usedLengthFormatted": "1.50",
        "usedWeight": 4.5,
        "temperatureBed": 65,
        "temperatureNozzle": 215,
        "filamentCost": "1.25",
        "electricityCost": "0.30",
        "otherCostLabel": "Glue",
        "otherCost": "0.10",
    }
    data.update(values)
    return data


def test_store_new_job(plugin, request_context, allowed):
    with request_context("PUT", json_body=edit()):
        call(plugin, "put_printjob", "null")

    (job,) = plugin._databaseManager.loadAllPrintJobs()
    assert job.fileName == "Edited.gcode"
    assert "<script>" not in job.noteHtml
    assert job.getFilamentModelByToolId("total").usedLength == 1500.0
    assert job.getCosts().totalCosts == pytest.approx(1.65)


def test_update_job_renames_the_snapshot_with_the_start_time(
    plugin, request_context, allowed, store_job
):
    databaseId = store_job()
    job = plugin._databaseManager.loadPrintJob(databaseId)
    oldSnapshot = plugin._cameraManager.buildSnapshotFilenameLocation(
        CameraManager.buildSnapshotFilename(job.printStartDateTime), False
    )
    with open(oldSnapshot, "wb") as image:
        image.write(b"png")

    with request_context(
        "PUT",
        json_body=edit(printStartDateTimeFormatted="13.03.2024 09:00", usedCost="2.50"),
    ):
        call(plugin, "put_printjob", str(databaseId))

    updated = plugin._databaseManager.loadPrintJob(databaseId)
    assert updated.fileName == "Edited.gcode"
    assert updated.printStartDateTime.strftime("%d.%m.%Y %H:%M") == "13.03.2024 09:00"
    assert not os.path.exists(oldSnapshot)
    newSnapshot = CameraManager.buildSnapshotFilename(updated.printStartDateTime)
    assert plugin._cameraManager.isSnapshotPresent(newSnapshot)
    temperatures = {
        t.sensorName: float(t.sensorValue) for t in updated.getTemperatureModels()
    }
    assert temperatures["bed"] == 65.0


def test_an_emptied_number_field_is_stored_as_unknown(
    plugin, request_context, allowed, store_job
):
    databaseId = store_job()

    with request_context("PUT", json_body=edit(usedWeight="", usedCost="", duration="")):
        call(plugin, "put_printjob", str(databaseId))

    updated = plugin._databaseManager.loadPrintJob(databaseId)
    total = updated.getFilamentModelByToolId("total")
    assert (updated.duration, total.usedWeight, total.usedCost) == (None, None, None)
    assert updated.noteText == "changed"


@pytest.mark.parametrize("isNew", [True, False])
def test_a_job_that_was_not_stored_is_no_success(
    plugin, request_context, allowed, store_job, fail, isNew
):
    databaseId = "null" if isNew else str(store_job())
    # The dialog only closes on success, so what was typed is still there.
    write = "insert" if isNew else "update"
    with fail(FilamentModel, write, 1406), request_context("PUT", json_body=edit()):
        answer = call(plugin, "put_printjob", databaseId)

    assert status(answer) == 500
    assert [message["action"] for message in sent(plugin)] == ["errorPopUp"]


@pytest.mark.parametrize(
    "method, handler, query",
    [
        ("PUT", "put_printjob", None),
        ("DELETE", "delete_printjob", None),
        ("DELETE", "delete_printjob", "databaseIds"),
        ("PUT", "put_select_printjob", None),
    ],
)
def test_a_missing_database_is_reported_before_a_job_is_touched(
    plugin, request_context, allowed, store_job, server_is_gone, method, handler, query
):
    databaseId = store_job()
    job = plugin._databaseManager.loadPrintJob(databaseId)
    image = CameraManager.buildSnapshotFilename(job.printStartDateTime)
    path = plugin._cameraManager.buildSnapshotFilenameLocation(image, False)
    with open(path, "wb") as file:
        file.write(b"png")

    with (
        server_is_gone(times=1),
        request_context(
            method,
            query={query: databaseId} if query else None,
            json_body=edit(printStartDateTimeFormatted="13.03.2024 09:00"),
        ),
        pytest.raises(OperationalError),
    ):
        # OctoPrint answers 500 then, and the dialog stays open.
        call(plugin, handler, databaseId)

    assert [message["action"] for message in sent(plugin)] == ["errorPopUp"]
    assert plugin._cameraManager.isSnapshotPresent(image)
    assert plugin._databaseManager.loadPrintJob(databaseId).noteText != "changed"


def test_a_job_deleted_meanwhile_cannot_be_saved(plugin, request_context, allowed):
    with request_context("PUT", json_body=edit()):
        answer = call(plugin, "put_printjob", "999")

    assert status(answer) == 404
    assert [message["action"] for message in sent(plugin)] == ["errorPopUp"]
    assert plugin._databaseManager.loadAllPrintJobs() == []


def test_update_job_reports_a_failed_snapshot_rename(
    plugin, request_context, allowed, store_job
):
    databaseId = store_job()
    plugin._cameraManager.renameSnapshotFilename = mock.Mock(side_effect=OSError("busy"))

    with request_context(
        "PUT", json_body=edit(printStartDateTimeFormatted="20.03.2024 09:00")
    ):
        call(plugin, "put_printjob", str(databaseId))

    assert (
        sent(plugin)[0]["title"] == "could not rename snapshot image to new startdatetime"
    )


@pytest.mark.parametrize("hasRows", [True, False])
def test_a_job_is_changed_without_reading_from_the_database_again(
    plugin, request_context, allowed, store_job, hasRows
):
    # The connection could break then, outside of what repeats a query and reports it.
    if hasRows:
        databaseId = store_job(costs=1.0)
    else:
        databaseId = PrintJobModel.create(fileName="Imported.gcode").databaseId
    job = plugin._databaseManager.loadPrintJob(databaseId)

    gone = OperationalError(2013, "Lost connection to MySQL server during query")
    database = plugin._databaseManager.getDatabase()
    with mock.patch.object(database, "execute_sql", side_effect=gone):
        with request_context("PUT"):
            plugin._updatePrintJobFromJson(job, edit(usedWeight="7.5"))

    assert plugin._databaseManager.updatePrintJob(job, withTemperatures=True)
    updated = plugin._databaseManager.loadPrintJob(databaseId)
    assert updated.getFilamentModelByToolId("total").usedWeight == 7.5
    assert updated.getCosts().totalCosts == pytest.approx(1.65)


def test_the_image_keeps_its_name_when_the_change_cannot_be_read(
    plugin, request_context, allowed, store_job
):
    databaseId = store_job()
    job = plugin._databaseManager.loadPrintJob(databaseId)
    image = plugin._cameraManager.buildSnapshotFilenameLocation(
        CameraManager.buildSnapshotFilename(job.printStartDateTime), False
    )
    with open(image, "wb") as file:
        file.write(b"png")

    changed = edit(printStartDateTimeFormatted="13.03.2024 09:00")
    with mock.patch.object(plugin, "_updatePrintJobFromJson", side_effect=ValueError):
        with request_context("PUT", json_body=changed), pytest.raises(ValueError):
            call(plugin, "put_printjob", str(databaseId))

    assert os.path.exists(image)


def test_force_close_edit_dialog(plugin, request_context, allowed):
    with request_context("PUT"):
        call(plugin, "put_forceCloseEditDialog")

    assert sent(plugin) == [{"action": "closeEditDialog"}]


def test_snapshot_routes(plugin, request_context, allowed, tmp_path):
    upload = tmp_path / "upload.png"
    upload.write_bytes(b"\x89PNG\r\n")
    plugin._cameraManager.takeSnapshot = mock.Mock()

    with request_context("POST", data={"file.path": str(upload)}):
        stored = body(call(plugin, "post_snapshot", "20240312-1445"))
    with request_context():
        image = call(plugin, "get_snapshot", "20240312-1445")
        image.direct_passthrough = False
        served = image.get_data()
        image.close()
    with request_context("PUT"):
        taken = body(call(plugin, "put_snapshot", "20240312-1445"))
    with request_context("DELETE"):
        call(plugin, "delete_snapshot", "20240312-1445")

    assert stored == {"snapshotFilename": "20240312-1445"}
    assert served == b"\x89PNG\r\n"
    assert taken == {"snapshotFilename": "20240312-1445"}
    plugin._cameraManager.takeSnapshot.assert_called_once()
    assert not plugin._cameraManager.isSnapshotPresent("20240312-1445")


def test_snapshot_upload_cannot_leave_the_snapshot_folder(
    plugin, request_context, allowed, tmp_path
):
    upload = tmp_path / "upload.png"
    upload.write_bytes(b"png")

    with request_context("POST", data={"file.path": str(upload)}):
        response = call(plugin, "post_snapshot", "../outside")

    assert response.status_code == 400
    assert upload.exists()


def test_snapshot_upload_ignores_paths_outside_the_temp_folder(
    plugin, request_context, allowed
):
    with request_context("POST", data={"file.path": "/etc/passwd"}):
        assert body(call(plugin, "post_snapshot", "x")) == {"snapshotFilename": "x"}


@pytest.mark.parametrize("externalInUse", [False, True])
def test_download_the_local_database(plugin, request_context, allowed, externalInUse):
    plugin._databaseManager._databaseSettings.useExternal = externalInUse

    with request_context():
        response = call(plugin, "get_download_database")
        response.close()

    assert response.status_code == 200
    assert response.headers["Content-Disposition"].endswith(".db")


def test_no_download_without_a_local_database(plugin, request_context, allowed):
    os.remove(plugin._databaseManager.getDatabaseFileLocation())

    with request_context():
        response = call(plugin, "get_download_database")

    assert response.status_code == 404


def test_unknown_routes_are_not_reached(plugin):
    # Guards the helper above: an unwrapped handler is the plain function.
    handler = inspect.unwrap(Plugin.get_printJob)
    assert not isinstance(handler, HTTPException)
    assert handler.__name__ == "get_printJob"
