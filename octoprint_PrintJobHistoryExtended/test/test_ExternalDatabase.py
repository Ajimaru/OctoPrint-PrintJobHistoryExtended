"""Testing a database, deleting its print jobs and copying the local ones into a shared
external database.

The external database is the one of the fixture "external" in conftest.py.
"""

# pylint: disable=protected-access,redefined-outer-name

import inspect
import json
import os
import socket
import sys
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime
from unittest import mock

import pytest
from peewee import InterfaceError, OperationalError
from playhouse.pool import PooledSqliteDatabase

from octoprint_PrintJobHistoryExtended import PrintJobHistoryExtendedPlugin as Plugin
from octoprint_PrintJobHistoryExtended.api import TransformPrintJob2JSON
from octoprint_PrintJobHistoryExtended.DatabaseManager import (
    CURRENT_DATABASE_SCHEME_VERSION,
    TRANSACTION_ATTEMPTS,
    DatabaseManager,
)
from octoprint_PrintJobHistoryExtended.models.CostModel import CostModel
from octoprint_PrintJobHistoryExtended.models.FilamentModel import FilamentModel
from octoprint_PrintJobHistoryExtended.models.PluginMetaDataModel import (
    PluginMetaDataModel,
)
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel
from octoprint_PrintJobHistoryExtended.models.TemperatureModel import TemperatureModel

API = "octoprint_PrintJobHistoryExtended.api.PrintJobHistoryExtendedAPI"
# The package offers the class under the name of its module.
databaseModule = sys.modules[DatabaseManager.__module__]
OWN = "Workshop"
OTHER = "Garage"
# The name this instance had before it was renamed.
FORMER = "Attic"


def use(plugin, settings):
    """Make a database the one in use."""
    plugin._databaseManager.assignNewDatabaseSettings(settings)
    assert plugin._databaseManager.connectToDatabase()


def store(plugin, store_job, *instanceNames):
    """Store a job with filaments, a temperature and costs per name, in the database in
    use."""
    for instanceName in instanceNames:
        plugin._databaseManager.setInstanceName(instanceName)
        CostModel.create(printJob=store_job(), totalCosts=1.0)
    plugin._databaseManager.setInstanceName(OWN)


def job_names(plugin, settings):
    """Instance names of the jobs in a database; checks that each has its rows."""
    database = plugin._databaseManager._buildDatabaseConnection(settings, pooled=False)
    with database.connection_context():
        jobs = list(PrintJobModel.select().execute(database))
        ids = {job.databaseId for job in jobs}
        for model in (FilamentModel, TemperatureModel, CostModel):
            rows = model.select().execute(database)
            assert {row.printJob_id for row in rows} == ids
    return sorted(job.instanceName for job in jobs)


def names_in_use(plugin):
    """Instance names of the jobs the plugin works with."""
    return sorted(job.instanceName for job in plugin._databaseManager.loadAllPrintJobs())


@pytest.fixture
def delete(plugin, request_context, external):
    """Call the route with the external database in the dialog; returns its answer."""
    dialog = {
        "useExternal": False,
        "databaseType": external.type,
        "databaseHost": external.host,
        "databasePort": external.port,
        "databaseName": external.name,
        "databaseUser": external.user,
        "databasePassword": external.password,
    }

    def call(databaseType):
        with mock.patch(API + ".Permissions"), request_context("POST", json_body=dialog):
            response = inspect.unwrap(Plugin.delete_database)(plugin, databaseType)
        return json.loads(response.get_data(as_text=True))["metadata"]

    return call


def test_the_local_database_is_emptied(plugin, store_job, local, delete):
    store(plugin, store_job, OWN, OTHER)

    assert delete("internal") == {
        "success": True,
        "errorMessage": None,
        "deletedJobCount": 2,
    }

    assert names_in_use(plugin) == []
    metaData = plugin._databaseManager.loadDatabaseMetaInformations()
    assert metaData["localSchemeVersion"] == CURRENT_DATABASE_SCHEME_VERSION
    store(plugin, store_job, OWN)
    assert job_names(plugin, local) == [OWN]


def test_emptying_the_local_database_keeps_the_external_one_in_use(
    plugin, store_job, local, external, delete
):
    store(plugin, store_job, OWN)
    use(plugin, external)
    store(plugin, store_job, OWN, OTHER)

    assert delete("internal")["deletedJobCount"] == 1

    assert job_names(plugin, local) == []
    assert names_in_use(plugin) == [OTHER, OWN]
    assert job_names(plugin, external) == [OTHER, OWN]


@pytest.mark.parametrize("externalInUse", [True, False])
def test_only_the_own_jobs_are_deleted_from_the_external_database(
    plugin, store_job, local, external, delete, externalInUse
):
    store(plugin, store_job, OWN)
    use(plugin, external)
    store(plugin, store_job, OWN, OTHER, OWN, OTHER)
    if not externalInUse:
        use(plugin, local)

    assert delete("external") == {
        "success": True,
        "errorMessage": None,
        "deletedJobCount": 2,
    }

    assert job_names(plugin, external) == [OTHER, OTHER]
    assert job_names(plugin, local) == [OWN]
    assert names_in_use(plugin) == ([OTHER, OTHER] if externalInUse else [OWN])


def test_jobs_without_a_name_are_deleted_as_well(plugin, store_job, external, delete):
    use(plugin, external)
    store(plugin, store_job, OWN, OTHER, "", " ", FORMER)
    # Older versions stored no name at all.
    forgotten = PrintJobModel.update(instanceName=None)
    forgotten.where(PrintJobModel.instanceName == FORMER).execute()

    assert delete("external")["deletedJobCount"] == 4

    assert job_names(plugin, external) == [OTHER]


def test_names_that_only_look_alike_are_other_instances(
    plugin, store_job, external, delete
):
    others = [OWN.lower(), OWN + " ", "Wörkshop"]
    use(plugin, external)
    store(plugin, store_job, OWN, *others)

    assert delete("external")["deletedJobCount"] == 1

    assert job_names(plugin, external) == sorted(others)


def test_more_jobs_are_deleted_than_fit_into_one_statement(
    plugin, store_job, external, delete
):
    use(plugin, external)
    store(plugin, store_job, OTHER, *[OWN] * 3)

    with mock.patch.object(databaseModule, "DELETE_BATCH_SIZE", 2):
        assert delete("external")["deletedJobCount"] == 3

    assert job_names(plugin, external) == [OTHER]


def test_a_failure_while_emptying_the_local_database_keeps_its_jobs(
    plugin, store_job, local, delete
):
    store(plugin, store_job, OWN)
    # The scheme version is written last, once the tables are new.
    with mock.patch.object(PluginMetaDataModel, "insert", side_effect=ValueError("full")):
        result = delete("internal")

    assert result["success"] is False
    assert job_names(plugin, local) == [OWN]


def test_a_failed_deletion_keeps_all_jobs(plugin, store_job, external, delete):
    use(plugin, external)
    store(plugin, store_job, OWN)
    # The jobs are deleted last, after their filaments, temperatures and costs.
    with mock.patch.object(PrintJobModel, "delete", side_effect=ValueError("locked")):
        result = delete("external")

    assert result["success"] is False
    assert result["errorMessage"]
    assert job_names(plugin, external) == [OWN]


def test_an_unreachable_external_database_is_reported(plugin, external, delete):
    refuse = mock.Mock(side_effect=ValueError("refused"))
    with mock.patch.object(plugin._databaseManager, "_buildDatabaseConnection", refuse):
        result = delete("external")

    assert result["success"] is False
    assert "refused" not in result["errorMessage"]


def test_nothing_is_deleted_without_an_instance_name(plugin, store_job, external, delete):
    use(plugin, external)
    store(plugin, store_job, OWN)
    plugin._databaseManager.setInstanceName("")

    assert delete("external")["success"] is False
    assert job_names(plugin, external) == [OWN]


def test_other_databases_are_unknown(plugin, request_context):
    with mock.patch(API + ".Permissions"), request_context("POST", json_body={}):
        response = inspect.unwrap(Plugin.delete_database)(plugin, "all")

    assert response.status_code == 404


@pytest.fixture
def copy(plugin, external):
    """Copy the local print jobs into the external database; returns the outcome."""
    return lambda: plugin._databaseManager.copyPrintJobDataToExternalDatabase(external)


def test_the_local_jobs_are_added_to_those_of_other_instances(
    plugin, store_job, local, external, copy
):
    use(plugin, external)
    store(plugin, store_job, OTHER)
    use(plugin, local)
    store(plugin, store_job, OWN, FORMER, OWN)

    result = copy()

    assert result["success"] is True
    assert result["copiedJobCount"] == 3
    assert result["skippedJobCount"] == 0
    assert result["totalJobCountAfterCopy"] == 4
    assert job_names(plugin, external) == sorted([OWN, OWN, FORMER, OTHER])
    assert names_in_use(plugin) == sorted([OWN, OWN, FORMER])


def test_nothing_is_copied_while_the_own_name_has_jobs_there(
    plugin, store_job, local, external, copy
):
    use(plugin, external)
    store(plugin, store_job, OWN, OWN)
    use(plugin, local)
    store(plugin, store_job, OWN)

    result = copy()

    assert result["success"] is False
    assert "2 print job(s) of 'Workshop'" in result["errorMessage"]
    # They may be from another OctoPrint, deleting them is not the only way out.
    assert "different name" in result["errorMessage"]
    assert job_names(plugin, external) == [OWN, OWN]


def test_a_name_that_only_looks_alike_does_not_stop_the_copy(
    plugin, store_job, local, external, copy
):
    use(plugin, external)
    store(plugin, store_job, OWN.lower())
    use(plugin, local)
    store(plugin, store_job, OWN)

    assert copy()["success"] is True
    assert job_names(plugin, external) == sorted([OWN, OWN.lower()])


# MySQL keeps whole seconds: a fraction is cut off or rounded, depending on the server.
@pytest.mark.parametrize("second", [45, 46])
def test_copying_again_after_a_deletion_doubles_no_jobs(
    plugin, store_job, local, external, delete, copy, second
):
    store(plugin, store_job, FORMER, OWN)
    PrintJobModel.update(
        printStartDateTime=datetime(2024, 3, 12, 14, 0, 45, 700000)
    ).where(PrintJobModel.instanceName == FORMER).execute()
    assert copy()["copiedJobCount"] == 2
    use(plugin, external)
    PrintJobModel.update(printStartDateTime=datetime(2024, 3, 12, 14, 0, second)).where(
        PrintJobModel.instanceName == FORMER
    ).execute()
    use(plugin, local)
    assert delete("external")["deletedJobCount"] == 1

    result = copy()

    assert (result["copiedJobCount"], result["skippedJobCount"]) == (1, 1)
    assert job_names(plugin, external) == sorted([FORMER, OWN])


def test_another_job_under_a_former_name_is_copied(
    plugin, store_job, local, external, copy
):
    use(plugin, external)
    store(plugin, store_job, FORMER)
    use(plugin, local)
    plugin._databaseManager.setInstanceName(FORMER)
    CostModel.create(printJob=store_job(start="13.03.2024 09:00", end="13.03.2024 10:00"))
    plugin._databaseManager.setInstanceName(OWN)

    result = copy()

    assert (result["copiedJobCount"], result["skippedJobCount"]) == (1, 0)
    assert job_names(plugin, external) == [FORMER, FORMER]


def test_a_local_file_that_does_not_exist_yet_is_not_made_by_looking(plugin, local):
    plugin._databaseManager.closeDatabase()
    os.remove(local.fileLocation)

    assert plugin._databaseManager.testDatabaseConnection(local) is None
    metaData = plugin._databaseManager.loadDatabaseMetaInformations(local)

    assert (metaData["success"], metaData["localJobCount"]) == (True, None)
    assert metaData["localErrorMessage"] is None
    assert not os.path.exists(local.fileLocation)


def test_a_broken_local_file_is_only_a_failure_when_it_is_selected(
    plugin, local, external
):
    plugin._databaseManager.closeDatabase()
    with open(local.fileLocation, "wb") as databaseFile:
        databaseFile.write(b"no database " * 100)

    metaData = plugin._databaseManager.loadDatabaseMetaInformations(local)
    assert metaData["success"] is False
    assert metaData["errorMessage"] == "Could not read the local database."
    assert metaData["localErrorMessage"] == "Could not read the local database."

    # Still told: there may be print jobs in it, they just cannot be copied.
    metaData = plugin._databaseManager.loadDatabaseMetaInformations(external)
    assert (metaData["success"], metaData["errorMessage"]) == (True, None)
    assert metaData["localErrorMessage"] == "Could not read the local database."


def test_the_database_in_use_is_told_whatever_the_dialog_describes(
    plugin, local, external
):
    for inUse, name in ((external, "external"), (local, "internal")):
        use(plugin, inUse)
        for dialog in (None, local, external):
            metaData = plugin._databaseManager.loadDatabaseMetaInformations(dialog)
            assert metaData["activeDatabase"] == name


def test_the_own_jobs_in_the_external_database_are_counted(plugin, store_job, external):
    use(plugin, external)
    store(plugin, store_job, OWN, OTHER, OWN, OWN.lower())

    metaData = plugin._databaseManager.loadDatabaseMetaInformations(external)

    assert metaData["externalJobCount"] == 4
    assert metaData["externalOwnJobCount"] == 2


def test_a_replace_tells_the_jobs_without_a_name_as_well(plugin, store_job, external):
    # They are deleted as well, but only the own ones stop a copy.
    use(plugin, external)
    store(plugin, store_job, OWN, OTHER, None, "")

    metaData = plugin._databaseManager.loadDatabaseMetaInformations(external)

    assert metaData["externalOwnJobCount"] == 1
    assert metaData["externalReplaceJobCount"] == 3


def test_an_older_external_database_can_be_looked_at(plugin, store_job, external):
    # Its tables may not have the columns the names are read from.
    use(plugin, external)
    store(plugin, store_job, OWN)
    PluginMetaDataModel.update(value=CURRENT_DATABASE_SCHEME_VERSION - 1).where(
        PluginMetaDataModel.key == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
    ).execute()
    plugin._databaseManager.getDatabase().execute_sql(
        "ALTER TABLE " + PrintJobModel._meta.table_name + " DROP COLUMN instanceName"
    )

    metaData = plugin._databaseManager.loadDatabaseMetaInformations(external)

    assert metaData["success"] is True
    assert metaData["externalSchemeVersion"] == CURRENT_DATABASE_SCHEME_VERSION - 1
    assert metaData["externalJobCount"] == 1
    assert metaData["externalOwnJobCount"] is None
    assert metaData["externalReplaceJobCount"] is None


def test_a_job_is_stored_although_a_dump_is_made_meanwhile(plugin, store_job, external):
    use(plugin, external)
    insert = FilamentModel.insert

    def insert_during_a_dump(*args, **kwargs):
        # A request has a thread of its own.
        request = threading.Thread(target=plugin._databaseManager.exportMySQLDatabaseDump)
        request.start()
        request.join()
        return insert(*args, **kwargs)

    with mock.patch.object(FilamentModel, "insert", insert_during_a_dump):
        store_job()

    assert names_in_use(plugin) == [OWN]


# --- The server gives up a transaction in favour of another instance

DEADLOCK = 1213
RECORD_CHANGED = 1020
LOCK_WAIT_TIMEOUT = 1205


@pytest.fixture
def popup(plugin):
    """The callback that shows errors in the browser."""
    with mock.patch.object(plugin._databaseManager, "sendErrorMessageToClient") as send:
        yield send


@pytest.mark.parametrize("code", [DEADLOCK, RECORD_CHANGED])
@pytest.mark.parametrize("model", [FilamentModel, TemperatureModel, CostModel])
def test_a_job_is_stored_once_after_a_conflict(
    plugin, store_job, external, fail, popup, model, code
):
    use(plugin, external)
    with fail(model, "insert", code):
        databaseId = store_job(costs=1.0)

    assert job_names(plugin, external) == [OWN]
    assert plugin._databaseManager.loadPrintJob(databaseId).fileName == "Benchy.gcode"
    # The filaments are a total and one tool.
    for storedModel, count in ((FilamentModel, 2), (TemperatureModel, 1), (CostModel, 1)):
        assert storedModel.select().count() == count
    popup.assert_not_called()


@pytest.mark.parametrize(
    "code, attempts", [(DEADLOCK, TRANSACTION_ATTEMPTS), (LOCK_WAIT_TIMEOUT, 1)]
)
def test_a_job_that_cannot_be_stored_is_reported_once(
    plugin, store_job, external, fail, popup, code, attempts
):
    use(plugin, external)
    with fail(FilamentModel, "insert", code, times=99) as calls:
        assert store_job(costs=1.0) is None

    assert len(calls) == attempts
    popup.assert_called_once()
    assert job_names(plugin, external) == []


@pytest.fixture
def changed_job(plugin, store_job, external):
    """A stored print job with a new note and one more temperature, not saved yet."""
    use(plugin, external)
    job = plugin._databaseManager.loadPrintJob(store_job(costs=1.0))
    job.noteText = "changed"
    job.addTemperatureModel(TemperatureModel(sensorName="tool0", sensorValue="200"))
    return job


def test_a_change_of_a_job_deleted_meanwhile_is_reported(
    plugin, changed_job, external, popup
):
    undo = mock.Mock()
    assert plugin._databaseManager.deletePrintJob(changed_job.databaseId)

    # Its new temperature must not stay behind without it.
    assert not plugin._databaseManager.updatePrintJob(
        changed_job, undo, withTemperatures=True
    )

    undo.assert_called_once()
    popup.assert_called_once_with(
        "PJH-DatabaseManager", "PrintJob not in database anymore!"
    )
    assert job_names(plugin, external) == []
    for model in (FilamentModel, TemperatureModel, CostModel):
        assert model.select().count() == 0


def test_saving_a_job_without_a_change_is_a_success(plugin, store_job, external, popup):
    # MySQL counts only the rows that an UPDATE really changed.
    use(plugin, external)
    job = plugin._databaseManager.loadPrintJob(store_job(costs=1.0))

    assert plugin._databaseManager.updatePrintJob(job, withTemperatures=True)
    popup.assert_not_called()


def test_a_job_with_unknown_values_can_be_changed(
    plugin, store_job, external, request_context, popup
):
    use(plugin, external)
    databaseId = store_job(costs=1.0)
    FilamentModel.update(usedWeight=None, usedCost=None).execute()
    job = plugin._databaseManager.loadPrintJob(databaseId)
    # The dialog sends back what it got, here with a new note.
    dialog = TransformPrintJob2JSON.transformPrintJobModel(job, plugin._file_manager)
    total = dialog["filamentModels"]["total"]
    assert (total["usedWeight"], total["usedCost"]) == ("", "")
    dialog.update(usedWeight="", usedCost="", noteText="changed")

    with mock.patch(API + ".Permissions"):
        with request_context("PUT", json_body=dialog):
            inspect.unwrap(Plugin.put_printjob)(plugin, str(databaseId))

    popup.assert_not_called()
    changed = plugin._databaseManager.loadPrintJob(databaseId)
    assert changed.noteText == "changed"
    assert changed.getFilamentModelByToolId("total").usedWeight is None


def test_a_new_job_with_empty_numbers_is_stored(plugin, external, popup):
    use(plugin, external)
    job = PrintJobModel(fileName="Benchy.gcode")
    job.addFilamentModel(
        FilamentModel(toolId="total", density="", diameter=" ", spoolCost="")
    )

    databaseId = plugin._databaseManager.insertPrintJob(job)

    popup.assert_not_called()
    stored = plugin._databaseManager.loadPrintJob(databaseId)
    total = stored.getFilamentModelByToolId("total")
    assert (total.density, total.diameter, total.spoolCost) == (None, None, None)


def read_job(plugin, databaseId):
    """Note and temperature sensors of a print job as stored."""
    job = plugin._databaseManager.loadPrintJob(databaseId)
    sensors = TemperatureModel.select().where(TemperatureModel.printJob == job)
    return job.noteText, sorted(row.sensorName for row in sensors)


def test_a_changed_job_is_saved_once_after_a_conflict(plugin, changed_job, fail, popup):
    undo = mock.Mock()
    with fail(CostModel, "update"):
        plugin._databaseManager.updatePrintJob(changed_job, undo, withTemperatures=True)

    assert read_job(plugin, changed_job.databaseId) == ("changed", ["bed", "tool0"])
    undo.assert_not_called()
    popup.assert_not_called()


def test_a_change_that_cannot_be_saved_is_undone_once(plugin, changed_job, fail, popup):
    undo = mock.Mock()
    with fail(CostModel, "update", times=99):
        plugin._databaseManager.updatePrintJob(changed_job, undo, withTemperatures=True)

    assert read_job(plugin, changed_job.databaseId) == ("note for Benchy.gcode", ["bed"])
    undo.assert_called_once()
    popup.assert_called_once()


def test_a_job_is_deleted_after_a_conflict(plugin, store_job, external, fail, popup):
    use(plugin, external)
    store(plugin, store_job, OTHER)
    databaseId = store_job(costs=1.0)
    with fail(PrintJobModel, "delete"):
        plugin._databaseManager.deletePrintJob(databaseId)

    assert job_names(plugin, external) == [OTHER]
    popup.assert_not_called()


def test_a_job_that_cannot_be_deleted_is_reported_once(
    plugin, store_job, external, fail, popup
):
    use(plugin, external)
    databaseId = store_job(costs=1.0)
    with fail(PrintJobModel, "delete", times=99):
        assert plugin._databaseManager.deletePrintJob(databaseId) is False

    assert job_names(plugin, external) == [OWN]
    popup.assert_called_once()


def test_the_own_jobs_are_deleted_after_a_conflict(
    plugin, store_job, external, delete, fail
):
    use(plugin, external)
    store(plugin, store_job, OWN, OTHER, OWN)
    with fail(PrintJobModel, "delete", RECORD_CHANGED):
        assert delete("external")["deletedJobCount"] == 2

    assert job_names(plugin, external) == [OTHER]


# --- The connection breaks


def cuts(*statements):
    """The connection breaks at each of the statements, and after the last one."""
    return pytest.mark.parametrize(
        "statement, stored",
        [(statement, False) for statement in statements] + [(statements[-1], True)],
    )


@cuts(
    "BEGIN",
    'INSERT INTO "pjh_printjobmodel"',
    'INSERT INTO "pjh_filamentmodel"',
    'INSERT INTO "pjh_temperaturemodel"',
    'INSERT INTO "pjh_costmodel"',
    "COMMIT",
)
def test_a_job_is_stored_once_when_the_connection_breaks(
    plugin, store_job, external, cut_connection, popup, statement, stored
):
    use(plugin, external)
    with cut_connection(statement, stored):
        databaseId = store_job(costs=1.0)

    popup.assert_not_called()
    assert job_names(plugin, external) == [OWN]
    assert plugin._databaseManager.loadPrintJob(databaseId).fileName == "Benchy.gcode"
    for storedModel, count in ((FilamentModel, 2), (TemperatureModel, 1), (CostModel, 1)):
        assert storedModel.select().count() == count


@cuts("BEGIN", 'INSERT INTO "pjh_temperaturemodel"', "COMMIT")
def test_a_changed_job_is_saved_once_when_the_connection_breaks(
    plugin, changed_job, cut_connection, popup, statement, stored
):
    undo = mock.Mock()
    with cut_connection(statement, stored):
        assert plugin._databaseManager.updatePrintJob(
            changed_job, undo, withTemperatures=True
        )

    assert read_job(plugin, changed_job.databaseId) == ("changed", ["bed", "tool0"])
    undo.assert_not_called()
    popup.assert_not_called()


@cuts("BEGIN", 'DELETE FROM "pjh_printjobmodel"', "COMMIT")
def test_a_job_is_deleted_when_the_connection_breaks(
    plugin, changed_job, external, cut_connection, popup, statement, stored
):
    with cut_connection(statement, stored):
        assert plugin._databaseManager.deletePrintJob(changed_job.databaseId)

    assert job_names(plugin, external) == []
    popup.assert_not_called()


@pytest.fixture
def other_job(plugin, store_job, local, external, changed_job):
    """A job in the local database with the id of the changed one in the external."""
    use(plugin, local)
    store(plugin, store_job, OTHER)
    other = PrintJobModel.get()
    assert other.databaseId == changed_job.databaseId
    use(plugin, external)
    return other


@pytest.fixture(params=["closed", "replaced"])
def change_settings(request, plugin, local):
    """Another thread saves other database settings: it closes the database in use, and
    connects to the local one a moment later."""

    def save():
        plugin._databaseManager.closeDatabase()
        if request.param == "replaced":
            use(plugin, local)

    def run():
        thread = threading.Thread(target=save)
        thread.start()
        thread.join()

    return run


def test_a_job_is_not_deleted_from_a_database_selected_meanwhile(
    plugin, local, external, other_job, cut_connection, change_settings, popup
):
    with cut_connection('DELETE FROM "pjh_printjobmodel"', onCut=change_settings):
        assert plugin._databaseManager.deletePrintJob(other_job.databaseId) is False

    assert job_names(plugin, external) == [OWN]
    assert job_names(plugin, local) == [OTHER]
    popup.assert_called_once()


def test_a_change_is_not_saved_in_a_database_selected_meanwhile(
    plugin,
    changed_job,
    local,
    external,
    other_job,
    cut_connection,
    change_settings,
    popup,
):
    undo = mock.Mock()
    with cut_connection('UPDATE "pjh_printjobmodel"', onCut=change_settings):
        assert not plugin._databaseManager.updatePrintJob(
            changed_job, undo, withTemperatures=True
        )

    undo.assert_called_once()
    popup.assert_called_once()
    for settings, name in ((external, OWN), (local, OTHER)):
        assert job_names(plugin, settings) == [name]
        use(plugin, settings)
        assert read_job(plugin, changed_job.databaseId) == (other_job.noteText, ["bed"])


def test_a_broken_connection_does_not_disturb_another_thread(
    plugin, store_job, external, cut_connection, popup
):
    use(plugin, external)
    first = store_job(costs=1.0)
    database = plugin._databaseManager.getDatabase()
    insert = FilamentModel.insert
    loaded = []

    def load():
        with cut_connection("SELECT"):
            loaded.append(plugin._databaseManager.loadPrintJob(first).databaseId)

    def insert_while_it_breaks(*args, **kwargs):
        if not loaded:
            request = threading.Thread(target=load)
            request.start()
            request.join()
        return insert(*args, **kwargs)

    with mock.patch.object(FilamentModel, "insert", insert_while_it_breaks):
        assert store_job(costs=1.0)

    assert loaded == [first]
    assert job_names(plugin, external) == [OWN, OWN]
    assert plugin._databaseManager.getDatabase() is database
    popup.assert_not_called()


def new_job():
    """A print job with one filament, not stored yet."""
    job = PrintJobModel(fileName="Benchy.gcode")
    job.addFilamentModel(FilamentModel(toolId="total", usedWeight=3.0))
    return job


def test_a_job_waits_for_a_server_that_restarts(plugin, external, server_is_gone, popup):
    use(plugin, external)
    with server_is_gone(times=2):
        assert plugin._databaseManager.insertPrintJob(new_job(), patience=30)

    assert names_in_use(plugin) == [OWN]
    popup.assert_not_called()


def test_without_patience_a_missing_server_is_reported_at_once(
    plugin, external, server_is_gone, popup
):
    use(plugin, external)
    with server_is_gone(times=2) as refused:
        assert plugin._databaseManager.insertPrintJob(new_job()) is None

    assert len(refused) == 1
    popup.assert_called_once()


def test_a_job_that_cannot_be_deleted_without_a_server_is_reported(
    plugin, changed_job, server_is_gone, popup
):
    with server_is_gone(times=1):
        assert plugin._databaseManager.deletePrintJob(changed_job.databaseId) is False

    assert names_in_use(plugin) == [OWN]
    popup.assert_called_once()


def test_a_server_that_stays_away_is_reported_once(
    plugin, external, server_is_gone, popup
):
    use(plugin, external)
    start = time.monotonic()
    with server_is_gone(times=100000) as refused:
        assert plugin._databaseManager.insertPrintJob(new_job(), patience=0.2) is None

    assert len(refused) > 1
    assert time.monotonic() - start < 5
    popup.assert_called_once()


def test_a_lost_connection_takes_the_unused_ones_with_it(plugin, tmp_path):
    # They broke as well, with the server or the network.
    manager = plugin._databaseManager
    pool = PooledSqliteDatabase(str(tmp_path / "pool.db"), check_same_thread=False)
    unused = []

    def leave_one_behind(others):
        pool.connect()
        unused.append(pool.connection())
        if others:
            thread = threading.Thread(target=leave_one_behind, args=(others - 1,))
            thread.start()
            thread.join()
        pool.close()

    leave_one_behind(others=2)
    assert len(set(map(id, unused))) == 3
    used = []

    def read():
        used.append(pool.connection())
        if len(used) == 1:
            raise OperationalError(2006, "MySQL server has gone away")
        return "read"

    with mock.patch.object(manager, "_database", pool):
        assert manager._executeWithRetry(read, "read") == "read"
    pool.close_all()

    first, second = used
    assert any(first is connection for connection in unused)
    assert not any(second is connection for connection in unused)


def test_connections_that_cannot_be_closed_do_not_stop_the_next_attempt(plugin):
    broken = mock.Mock()
    broken.is_closed.side_effect = InterfaceError(0, "")

    plugin._databaseManager._discardConnections(broken)

    broken.is_closed.assert_called_once()


@pytest.mark.parametrize(
    "other, isStored",
    [
        ({}, True),
        ({"instanceName": OTHER}, False),
        ({"fileName": "Rocket.gcode"}, False),
    ],
)
def test_a_new_job_counts_as_stored_only_if_it_is_the_same(
    plugin, store_job, external, other, isStored
):
    # After a restart the server can give the id out again, to a job of another instance.
    use(plugin, external)
    job = plugin._databaseManager.loadPrintJob(store_job(costs=1.0))
    PrintJobModel.update(**(other or {"noteText": "same"})).execute()

    wasStored = plugin._databaseManager._wasStored(
        plugin._databaseManager.getDatabase(), job, [job, job.getCosts()]
    )

    assert wasStored is isStored


def test_a_new_row_counts_as_stored_only_with_its_job(plugin, store_job, external):
    use(plugin, external)
    manager = plugin._databaseManager
    job = manager.loadPrintJob(store_job(costs=1.0))
    otherJob = manager.loadPrintJob(store_job(costs=1.0))
    database = manager.getDatabase()

    assert manager._wasStored(database, job, [job.getCosts()])
    assert not manager._wasStored(database, job, [otherJob.getCosts()])
    assert not manager._wasStored(database, job, [CostModel()])
    assert not manager._wasStored(database, job, [])


def test_reading_and_storing_a_job_share_the_patience(plugin):
    patience = []

    def take_a_while(operation, operationName, seconds, token):
        patience.append(seconds)
        time.sleep(0.05)
        return []

    manager = plugin._databaseManager
    with mock.patch.object(manager, "_executeWithRetry", take_a_while):
        assert manager.insertPrintJob(new_job(), patience=30) is None

    assert patience[0] == 30
    assert 0 < patience[1] <= 29.95


@pytest.fixture
def cut_for_good(cut_connection, server_is_gone):
    """Break the connection at a statement; from then on the server is not reachable."""

    @contextmanager
    def cut(statement, stored=False):
        gone = server_is_gone(times=100000)
        with cut_connection(statement, stored, onCut=gone.__enter__):
            try:
                yield
            finally:
                gone.__exit__(None, None, None)

    return cut


@pytest.mark.parametrize(
    "statement, stored, isKnown",
    [
        ('INSERT INTO "pjh_costmodel"', False, True),
        ("COMMIT", False, False),
        ("COMMIT", True, False),
    ],
)
def test_it_is_told_when_nobody_knows_if_a_job_was_stored(
    plugin, store_job, external, cut_for_good, popup, statement, stored, isKnown
):
    use(plugin, external)
    with cut_for_good(statement, stored):
        assert store_job(costs=1.0) is None

    popup.assert_called_once()
    text = popup.call_args[0][1]
    # Stored a second time without a look at the table, it would be there twice.
    assert ("It may be there already: reload the table" in text) is not isKnown
    assert ("Could not insert the printjob" in text) is isKnown
    assert job_names(plugin, external) == ([OWN] if stored else [])


def test_a_job_that_was_looked_for_in_vain_is_known_not_to_be_stored(
    plugin, store_job, external, cut_connection, fail, popup
):
    use(plugin, external)
    refused = fail(FilamentModel, "insert", 1406, times=99)
    with cut_connection("COMMIT", onCut=refused.__enter__):
        try:
            assert store_job(costs=1.0) is None
        finally:
            refused.__exit__(None, None, None)

    popup.assert_called_once()
    assert "Could not insert the printjob" in popup.call_args[0][1]
    assert job_names(plugin, external) == []


@pytest.mark.parametrize("statement, isKnown", [("COMMIT", False), ("BEGIN", True)])
def test_it_is_told_when_nobody_knows_if_a_change_was_stored(
    plugin, changed_job, cut_for_good, popup, statement, isKnown
):
    undo = mock.Mock()
    with cut_for_good(statement):
        assert not plugin._databaseManager.updatePrintJob(changed_job, undo)

    undo.assert_called_once()
    popup.assert_called_once()
    text = popup.call_args[0][1]
    assert ("Reload the table to see whether" in text) is not isKnown
    assert ("Could not update the printjob" in text) is isKnown
    assert "Benchy.gcode" in text


def test_a_waiting_job_goes_to_the_database_selected_meanwhile(
    plugin, local, external, server_is_gone, popup
):
    use(plugin, external)
    with server_is_gone(times=1, onRefusal=lambda: use(plugin, local)):
        assert plugin._databaseManager.insertPrintJob(new_job(), patience=30)

    assert names_in_use(plugin) == [OWN]
    use(plugin, external)
    assert names_in_use(plugin) == []
    popup.assert_not_called()


def test_a_job_and_its_rows_are_stored_in_the_same_database(
    plugin, store_job, local, external, change_settings, popup
):
    use(plugin, external)
    database = plugin._databaseManager.getDatabase()
    execute = database.execute_sql
    changed = []

    def execute_and_change(sql, *args, **kwargs):
        result = execute(sql, *args, **kwargs)
        isJob = sql.replace("`", '"').startswith('INSERT INTO "pjh_printjobmodel"')
        if isJob and not changed:
            changed.append(True)
            change_settings()
        return result

    with mock.patch.object(database, "execute_sql", execute_and_change):
        assert store_job(costs=1.0)

    assert changed
    popup.assert_not_called()
    stored = []
    for settings in (local, external):
        use(plugin, settings)
        jobs = [job.databaseId for job in PrintJobModel.select()]
        stored += jobs
        rows = [
            row["printJob"]
            for model in (FilamentModel, TemperatureModel, CostModel)
            for row in model.select().dicts()
        ]
        # The filaments are a total and one tool.
        assert sorted(rows) == jobs * 4
    assert len(stored) == 1


TABLE = {
    "from": 0,
    "to": 10,
    "sortColumn": "printStartDateTime",
    "sortOrder": "desc",
    "filterName": "all",
}


@pytest.mark.parametrize(
    "read, arguments",
    [
        ("loadPrintJob", [1]),
        ("loadSelectedPrintJobs", ["1"]),
        ("loadAllPrintJobs", []),
        ("loadPrintJobsByQuery", [TABLE]),
        ("countPrintJobsByQuery", [TABLE]),
        ("loadCalendarJobs", [date(2024, 3, 1), date(2024, 3, 31), "all"]),
        ("loadKnownInstanceNames", []),
        ("calculatePrintJobsStatisticByQuery", [TABLE]),
    ],
)
def test_reading_without_a_server_is_reported_once(
    plugin, store_job, external, server_is_gone, popup, read, arguments
):
    use(plugin, external)
    store_job(costs=1.0)
    query = getattr(plugin._databaseManager, read)
    with server_is_gone(times=1), pytest.raises(OperationalError):
        query(*arguments)

    popup.assert_called_once()
    # The server is back.
    query(*arguments)
    popup.assert_called_once()


def test_a_read_within_the_statistic_does_not_report_a_second_time(
    plugin, store_job, external, popup
):
    use(plugin, external)
    store_job(costs=1.0)
    manager = plugin._databaseManager
    refuse = mock.Mock(side_effect=OperationalError(1142, "SELECT command denied"))
    with mock.patch.object(manager.getDatabase(), "execute_sql", refuse):
        with pytest.raises(OperationalError):
            manager.calculatePrintJobsStatisticByQuery(TABLE)

    popup.assert_called_once()


def test_a_failed_change_without_a_file_name_is_reported(
    plugin, changed_job, fail, popup
):
    changed_job.fileName = None
    with fail(CostModel, "update", LOCK_WAIT_TIMEOUT):
        assert plugin._databaseManager.updatePrintJob(changed_job) is False

    popup.assert_called_once()


@pytest.mark.skipif(
    "PJHE_TEST_MYSQL" not in os.environ, reason="the dump needs a MySQL server"
)
def test_a_dump_replaces_the_jobs_in_the_database(plugin, store_job, external):
    use(plugin, external)
    store(plugin, store_job, OWN, OTHER)
    dump = plugin._databaseManager.exportMySQLDatabaseDump()["dump"]
    store(plugin, store_job, FORMER)

    database = plugin._databaseManager._buildDatabaseConnection(external, pooled=False)
    with database.connection_context():
        for statement in dump.strip().split(";\n"):
            database.cursor().execute(statement)

    assert job_names(plugin, external) == [OTHER, OWN]


def look_at(plugin, look, port, name="history"):
    """The reason why a database on this computer cannot be looked at."""
    settings = DatabaseManager.DatabaseSettings()
    settings.useExternal = True
    settings.type = "mysql"
    settings.host = "127.0.0.1"
    settings.port = port
    settings.name = name
    settings.user = settings.password = "history"
    outcome = getattr(plugin._databaseManager, look)(settings)
    if look == "testDatabaseConnection":
        return outcome
    assert outcome["success"] is False
    return outcome["errorMessage"]


LOOKS = pytest.mark.parametrize(
    "look", ["testDatabaseConnection", "loadDatabaseMetaInformations"]
)


@LOOKS
def test_a_closed_port_is_named_as_the_reason(plugin, look, caplog):
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]

    reason = look_at(plugin, look, port)

    assert reason == "Could not reach the database server. Check host and port."
    # The details are only in the log.
    assert "127.0.0.1" in caplog.text


@LOOKS
@pytest.mark.parametrize("name", ["", None])
def test_a_missing_name_is_named_as_the_reason(plugin, look, name):
    assert look_at(plugin, look, 3306, name) == "The name of the database is missing."


@pytest.mark.parametrize(
    "look, reason",
    [
        (
            "testDatabaseConnection",
            "Could not connect to the database. See octoprint.log for details.",
        ),
        ("loadDatabaseMetaInformations", "Could not read external database meta data."),
    ],
)
def test_an_unknown_reason_is_only_in_the_log(plugin, look, reason, caplog):
    refuse = mock.Mock(side_effect=ValueError("secret detail"))
    with mock.patch.object(plugin._databaseManager, "_buildConnectionToLook", refuse):
        assert look_at(plugin, look, 3306) == reason

    assert "secret detail" in caplog.text


@LOOKS
def test_a_server_that_never_answers_is_given_up(plugin, look):
    outcome = []
    limits = {"LOOK_CONNECT_TIMEOUT": 0.2, "LOOK_READ_TIMEOUT": 0.2}
    with socket.create_server(("127.0.0.1", 0)) as silent:
        port = silent.getsockname()[1]
        with mock.patch.multiple(databaseModule, **limits):
            thread = threading.Thread(
                target=lambda: outcome.append(look_at(plugin, look, port)), daemon=True
            )
            thread.start()
            thread.join(5)
            assert not thread.is_alive()

    assert outcome == ["The database server did not answer in time."]


# --- A server that hangs


@pytest.fixture
def mysql_settings():
    """Settings of an external database that nothing is connected to."""
    settings = DatabaseManager.DatabaseSettings()
    settings.useExternal = True
    settings.type = "mysql"
    settings.host = "127.0.0.1"
    settings.port = 3306
    settings.name = settings.user = settings.password = "history"
    return settings


def test_a_job_is_given_up_on_a_server_that_hangs(plugin, mysql_settings, popup):
    manager = plugin._databaseManager
    limits = {
        "SERVER_CONNECT_TIMEOUT": 0.2,
        "SERVER_READ_TIMEOUT": 0.2,
        "SERVER_WRITE_TIMEOUT": 0.2,
    }
    stored = []

    def store_in_silence():
        manager.assignNewDatabaseSettings(mysql_settings)
        assert manager.connectToDatabase() is False
        popup.reset_mock()
        stored.append(manager.insertPrintJob(new_job()))

    # It takes the connection, as the system does for a server that is stuck.
    with socket.create_server(("127.0.0.1", 0)) as silent:
        mysql_settings.port = silent.getsockname()[1]
        with mock.patch.multiple(databaseModule, **limits):
            thread = threading.Thread(target=store_in_silence, daemon=True)
            thread.start()
            thread.join(5)
            assert not thread.is_alive()

    assert stored == [None]
    popup.assert_called_once()


def test_only_the_connections_in_daily_use_have_limits(plugin, mysql_settings):
    # An import, a dump or an upgrade of the scheme may take long and must not be cut off.
    build = plugin._databaseManager._buildDatabaseConnection
    names = ("connect_timeout", "read_timeout", "write_timeout")

    daily = build(mysql_settings).connect_params
    long = build(mysql_settings, pooled=False).connect_params

    assert [daily[name] for name in names] == [5, 30, 30]
    assert not set(names) & set(long)


def test_the_scheme_is_upgraded_over_a_connection_of_its_own(plugin, store_job, external):
    use(plugin, external)
    store(plugin, store_job, OWN)
    manager = plugin._databaseManager
    inUse = manager.getDatabase()
    inUse.execute_sql("ALTER TABLE pjh_costmodel DROP COLUMN sparePartsCost")
    PluginMetaDataModel.update(value="11").where(
        PluginMetaDataModel.key == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
    ).execute()
    statements = []
    execute = inUse.execute_sql

    def log(sql, *args, **kwargs):
        statements.append(sql)
        return execute(sql, *args, **kwargs)

    with mock.patch.object(inUse, "execute_sql", log):
        result = manager.upgradeDatabaseScheme()

    assert result["success"] is True
    assert result["schemeVersion"] == CURRENT_DATABASE_SCHEME_VERSION
    assert not [sql for sql in statements if sql.startswith("ALTER")]
    columns = [column.name for column in inUse.get_columns("pjh_costmodel")]
    assert "sparePartsCost" in columns
    assert names_in_use(plugin) == [OWN]
