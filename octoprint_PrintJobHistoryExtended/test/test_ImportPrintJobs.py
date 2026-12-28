"""Importing print jobs from a CSV file, a database file and a SQL dump.

Every import is all or nothing, and in a shared external database a Replace touches only
the print jobs of this instance.
"""

# pylint: disable=protected-access,redefined-outer-name

import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from unittest import mock

import pytest
from conftest import TEMPERATURES_AS_TEXT
from peewee import SqliteDatabase
from pymysql.converters import escape_item

from octoprint_PrintJobHistoryExtended.common import SQLDump
from octoprint_PrintJobHistoryExtended.DatabaseManager import (
    CURRENT_DATABASE_SCHEME_VERSION,
    MODELS,
    DatabaseManager,
)
from octoprint_PrintJobHistoryExtended.models.CostModel import CostModel
from octoprint_PrintJobHistoryExtended.models.FilamentModel import FilamentModel
from octoprint_PrintJobHistoryExtended.models.PluginMetaDataModel import (
    PluginMetaDataModel,
)
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel
from octoprint_PrintJobHistoryExtended.models.TemperatureModel import TemperatureModel

# The package offers the class under the name of its module.
databaseModule = sys.modules[DatabaseManager.__module__]
OWN = "Workshop"
OTHER = "Garage"
START = datetime(2024, 3, 12, 14, 45, 33)
INCOMPLETE = "The dump file is incomplete. Export it again."
FAILED = "The import failed, nothing was changed. See octoprint.log for details."
CURRENT = CURRENT_DATABASE_SCHEME_VERSION


def make_job(instanceName, fileName="Benchy.gcode", start=START, **values):
    """A print job with two filament rows, two temperatures and costs."""
    job = PrintJobModel(
        instanceName=instanceName,
        fileName=fileName,
        printStartDateTime=start,
        printStatusResult="success",
        duration=90,
        **values,
    )
    for toolId in ("total", "tool0"):
        job.addFilamentModel(FilamentModel(toolId=toolId, usedLength=1000.5))
    for sensorName in ("bed", "tool0"):
        job.addTemperatureModel(TemperatureModel(sensorName=sensorName, sensorValue=60.0))
    job.setCosts(CostModel(totalCosts=1.25, otherCostLabel=fileName))
    return job


def use(plugin, settings):
    """Make a database the one in use."""
    plugin._databaseManager.assignNewDatabaseSettings(settings)
    assert plugin._databaseManager.connectToDatabase()


def store(plugin, *jobs):
    """Store print jobs in the database in use."""
    for job in jobs:
        assert plugin._databaseManager.insertPrintJob(job)


def forget_name(plugin, fileName):
    """Take the instance name off a print job in the database in use."""
    query = PrintJobModel.update(instanceName=None)
    assert query.where(PrintJobModel.fileName == fileName).execute() == 1


def raw_rows(plugin, instanceName=None):
    """All rows of the database in use, or those of one instance's print jobs."""
    database = plugin._databaseManager._buildDatabaseConnection(pooled=False)
    with database.connection_context():
        rows = {
            model: sorted(
                map(repr, model.select().dicts().execute(database)),
            )
            for model in MODELS
        }
        if instanceName is None:
            return rows
        ids = [
            job.databaseId
            for job in PrintJobModel.select().execute(database)
            if job.instanceName == instanceName
        ]
        return {
            model: sorted(
                repr(row)
                for row in model.select().dicts().execute(database)
                if row.get("printJob", row["databaseId"]) in ids
            )
            for model in MODELS[1:]
        }


def jobs_in_use(plugin):
    """Instance and file name of the print jobs in use; checks that each has its rows."""
    jobs = plugin._databaseManager.loadAllPrintJobs()
    for job in jobs:
        assert {f.toolId for f in job.getFilamentModels()} == {"total", "tool0"}
        assert [t.sensorName for t in job.getTemperatureModels()] == ["bed", "tool0"]
        assert job.getCosts().otherCostLabel == job.fileName
    for model in (FilamentModel, TemperatureModel, CostModel):
        rows = {row.printJob_id for row in model.select()}
        assert rows == {job.databaseId for job in jobs}
    return sorted((job.instanceName, job.fileName) for job in jobs)


def outcome(imported, existing=0, otherInstance=0):
    """The result of an import that went well."""
    return {
        "success": True,
        "errorMessage": None,
        "importedPrintJobCount": imported,
        "skippedExistingCount": existing,
        "skippedOtherInstanceCount": otherInstance,
    }


def refusal(errorMessage):
    """The result of an import that changed nothing."""
    return dict(outcome(0), success=False, errorMessage=errorMessage)


def dump_of(*rows, schemeVersion=CURRENT):
    """A dump with the given (model, values) as the plugin writes them."""
    lines = [SQLDump.MARKER, SQLDump.SCHEME_VERSION + str(schemeVersion), ""]
    lines += SQLDump.OPENING
    for model in MODELS:
        table = model._meta.table_name
        lines += [
            "DROP TABLE IF EXISTS `" + table + "`;",
            "CREATE TABLE `" + table + "` (",
            "  `databaseId` int(11) NOT NULL AUTO_INCREMENT",
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;",
            "",
        ]
        for rowModel, values in rows:
            if rowModel is model:
                lines.append(
                    "INSERT INTO `%s` (%s) VALUES (%s);"
                    % (
                        table,
                        ", ".join("`" + name + "`" for name in values),
                        ", ".join(escape_item(v, "utf8mb4") for v in values.values()),
                    )
                )
    lines.append(SQLDump.CLOSING)
    return "\n".join(lines)


def rows_of(*jobs, firstId=70):
    """The (model, values) of print jobs, as the tables of a database hold them."""
    rows = []
    for jobId, job in enumerate(jobs, firstId):
        rows.append((PrintJobModel, dict(columns_of(job), databaseId=jobId)))
        children = [*job.getFilamentModels(), *job.getTemperatureModels(), job.getCosts()]
        for child in children:
            values = dict(columns_of(child), databaseId=len(rows), printJob_id=jobId)
            rows.append((type(child), values))
    return rows


def columns_of(model):
    """The values of a model by the name of their column."""
    return {
        field.column_name: field.db_value(model.__data__.get(name))
        for name, field in model._meta.fields.items()
    }


@pytest.fixture
def csv(plugin):
    """Import print jobs as read from a CSV file."""
    return lambda mode, *jobs: plugin._databaseManager.importPrintJobs(list(jobs), mode)


@pytest.fixture
def dump(plugin):
    """Import print jobs from a dump."""

    def run(mode, *jobs):
        return plugin._databaseManager.importMySQLDatabaseDump(
            dump_of(*rows_of(*jobs)), mode
        )

    return run


@pytest.fixture
def database_file(tmp_path, plugin):
    """Make a database file with print jobs; returns its path."""

    def build(*jobs, statements=()):
        path = str(tmp_path / "upload.db")
        manager = DatabaseManager(plugin._logger, False)
        manager.setInstanceName("")
        manager._databaseSettings.fileLocation = path
        database = SqliteDatabase(path)
        with mock.patch.object(manager, "_database", database):
            database.bind(MODELS)
            try:
                manager._createDatabaseTables()
                for job in jobs:
                    assert manager.insertPrintJob(job)
                for statement in statements:
                    database.execute_sql(statement)
            finally:
                database.close()
                plugin._databaseManager.getDatabase().bind(MODELS)
        return path

    return build


@pytest.fixture
def db_file(plugin, database_file):
    """Import print jobs from a database file."""
    return lambda mode, *jobs: plugin._databaseManager.restoreFromSQLiteFile(
        database_file(*jobs), mode
    )


@pytest.fixture(params=["csv", "dump"])
def into_external(request, plugin, external):
    """Import into the external database, which is in use."""
    use(plugin, external)
    return request.getfixturevalue(request.param)


@pytest.fixture(params=["csv", "db_file"])
def into_local(request):
    """Import into the local database."""
    return request.getfixturevalue(request.param)


@pytest.fixture(params=["csv local", "db_file local", "csv external", "dump external"])
def into_any(request, plugin):
    """Import into the database in use, for each kind of file and database."""
    kind, database = request.param.split()
    if database == "external":
        use(plugin, request.getfixturevalue("external"))
    return request.getfixturevalue(kind)


# --- Replace


def test_replace_in_a_shared_database_leaves_the_other_instances_alone(
    plugin, into_external
):
    store(plugin, make_job(OWN, "Old.gcode"), make_job(OTHER, "Theirs.gcode"))
    store(plugin, make_job(OWN, "Nameless.gcode"), make_job(OWN.lower(), "Alike.gcode"))
    forget_name(plugin, "Nameless.gcode")
    theirs = raw_rows(plugin, OTHER), raw_rows(plugin, OWN.lower())

    result = into_external(
        "replace",
        make_job(OWN, "New.gcode"),
        make_job(OTHER, "NotOurs.gcode"),
        make_job(None, "Unnamed.gcode"),
    )

    assert result == outcome(2, otherInstance=1)
    assert jobs_in_use(plugin) == [
        (OTHER, "Theirs.gcode"),
        (OWN, "New.gcode"),
        (OWN, "Unnamed.gcode"),
        (OWN.lower(), "Alike.gcode"),
    ]
    assert (raw_rows(plugin, OTHER), raw_rows(plugin, OWN.lower())) == theirs


@pytest.mark.parametrize("code", [1213, 1020])
def test_a_replace_runs_again_after_a_conflict(plugin, into_external, fail, code):
    store(plugin, make_job(OWN, "Old.gcode"), make_job(OTHER, "Theirs.gcode"))

    # The costs are written last.
    with fail(CostModel, "insert_many", code):
        result = into_external("replace", make_job(OWN, "New.gcode"))

    assert result == outcome(1)
    assert jobs_in_use(plugin) == [(OTHER, "Theirs.gcode"), (OWN, "New.gcode")]


def test_replace_in_a_shared_database_needs_own_jobs_in_the_file(plugin, into_external):
    store(plugin, make_job(OWN), make_job(OTHER))
    before = raw_rows(plugin)

    result = into_external("replace", make_job(OTHER, "NotOurs.gcode"))

    assert result == refusal(
        "The file holds no print jobs of this OctoPrint instance. Nothing was changed."
    )
    assert raw_rows(plugin) == before


def test_replace_in_a_shared_database_needs_an_instance_name(plugin, into_external):
    store(plugin, make_job(OWN), make_job(OTHER))
    before = raw_rows(plugin)
    plugin._databaseManager.setInstanceName("")

    result = into_external("replace", make_job(None))

    assert result == refusal("This OctoPrint instance has no name.")
    assert raw_rows(plugin) == before


def test_replace_in_the_local_database_takes_over_all_jobs(plugin, into_local):
    store(plugin, make_job(OWN, "Old.gcode"), make_job(OTHER, "Old2.gcode"))

    result = into_local(
        "replace",
        make_job(OWN, "New.gcode"),
        make_job(OTHER, "Theirs.gcode"),
        make_job(None, "Unnamed.gcode"),
    )

    assert result == outcome(3)
    assert jobs_in_use(plugin) == [
        (OTHER, "Theirs.gcode"),
        (OWN, "New.gcode"),
        (OWN, "Unnamed.gcode"),
    ]


def test_replace_leaves_no_rows_of_jobs_that_are_long_gone(plugin, csv):
    # They would show up in the first job that gets their id.
    store(plugin, make_job(OWN))
    PrintJobModel.delete().execute()

    assert csv("replace", make_job(OWN, "New.gcode")) == outcome(1)

    assert jobs_in_use(plugin) == [(OWN, "New.gcode")]


# --- Append


def test_append_skips_what_is_there_and_keeps_the_names(plugin, into_any):
    store(plugin, make_job(OWN), make_job(OTHER), make_job(OWN, "Nameless.gcode"))
    forget_name(plugin, "Nameless.gcode")
    before = raw_rows(plugin)

    result = into_any(
        "append",
        make_job(OWN),
        make_job(None, "Nameless.gcode"),
        make_job(OTHER),
        make_job(OTHER, "Theirs.gcode"),
        make_job(OWN, start=START.replace(day=13)),
        make_job(None, "Unnamed.gcode"),
    )

    assert result == outcome(3, existing=3)
    names = PrintJobModel.select(PrintJobModel.instanceName, PrintJobModel.fileName)
    assert sorted(names.tuples(), key=str) == sorted(
        [
            (OWN, "Benchy.gcode"),
            (OWN, "Benchy.gcode"),
            (OTHER, "Benchy.gcode"),
            (OTHER, "Theirs.gcode"),
            (None, "Nameless.gcode"),
            (OWN, "Unnamed.gcode"),
        ],
        key=str,
    )
    after = raw_rows(plugin)
    assert all(set(before[model]) <= set(after[model]) for model in MODELS)


def test_the_same_file_can_be_appended_again(plugin, into_any):
    jobs = [make_job(OWN), make_job(OTHER), make_job(OWN, "Second.gcode")]
    assert into_any("append", *jobs) == outcome(3)
    before = raw_rows(plugin)

    jobs = [make_job(OWN), make_job(OTHER), make_job(OWN, "Second.gcode")]
    assert into_any("append", *jobs) == outcome(0, existing=3)

    assert raw_rows(plugin) == before


@pytest.mark.parametrize(
    "stored, start, skipped",
    [
        # Files of older versions only hold minutes.
        (START, START.replace(second=0), 1),
        (START, START.replace(second=0, minute=44), 0),
        (START.replace(second=0), START, 0),
        # MySQL has no fractions, some servers round them up.
        (START.replace(microsecond=700000), START, 1),
        (START.replace(microsecond=700000), START.replace(second=34), 1),
        (START.replace(second=34), START.replace(microsecond=700000), 1),
        (START, START.replace(second=36), 0),
    ],
)
def test_what_counts_as_the_same_start(plugin, csv, stored, start, skipped):
    store(plugin, make_job(OWN, start=stored))

    assert csv("append", make_job(OWN, start=start)) == outcome(1 - skipped, skipped)


@pytest.mark.parametrize("mode", ["append", "replace"])
def test_a_job_that_is_in_the_file_twice_is_imported_once(plugin, csv, mode):
    minute = START.replace(second=0)
    jobs = [make_job(OWN), make_job(None), make_job(OTHER)]
    # Two prints within the same minute, as an older file holds them.
    jobs += [make_job(OWN, "Failed.gcode", minute, fileSize=size) for size in (1, 2)]
    jobs[-1].duration = 20

    assert csv(mode, *jobs) == outcome(4, existing=1)


# --- all or nothing


@pytest.mark.parametrize("mode", ["append", "replace"])
def test_an_import_that_fails_half_way_changes_nothing(plugin, into_any, mode):
    store(plugin, make_job(OWN), make_job(OTHER))
    before = raw_rows(plugin)
    failure = mock.Mock(side_effect=ValueError("secret.host refused"))
    # The costs are written last; a database file is copied as a whole.
    with (
        mock.patch.object(CostModel, "insert_many", failure),
        mock.patch.object(plugin._databaseManager, "_copySQLiteFile", failure),
    ):
        result = into_any(mode, make_job(OWN, "New.gcode"), make_job(None, "B.gcode"))

    assert result == refusal(FAILED)
    assert failure.called
    assert raw_rows(plugin) == before
    store(plugin, make_job(OWN, "Later.gcode"))


@pytest.mark.parametrize("mode", ["append", "replace"])
def test_an_import_waits_for_no_other_import(plugin, into_any, mode):
    store(plugin, make_job(OWN))
    before = raw_rows(plugin)

    with plugin._databaseManager._copyDatabaseLock:
        result = into_any(mode, make_job(OWN, "New.gcode"))

    assert result == refusal("Another import or copy is still running.")
    assert raw_rows(plugin) == before
    assert into_any(mode, make_job(OWN, "New.gcode"))["success"]


@pytest.mark.parametrize("mode", ["append", "replace"])
def test_nothing_is_imported_from_a_file_without_jobs(plugin, into_external, mode):
    store(plugin, make_job(OWN))
    before = raw_rows(plugin)

    assert into_external(mode) == refusal("The file holds no print jobs.")

    assert raw_rows(plugin) == before


@pytest.mark.parametrize("mode", ["append", "replace"])
def test_a_shared_database_with_another_scheme_is_left_alone(plugin, into_external, mode):
    store(plugin, make_job(OWN))
    PluginMetaDataModel.update(value=CURRENT - 1).execute()
    before = raw_rows(plugin)

    result = into_external(mode, make_job(OWN, "New.gcode"))

    assert result["success"] is False
    assert result["errorMessage"] == (
        "The database in use has scheme version %s, but this plugin needs version %s. "
        "Upgrade the database first." % (CURRENT - 1, CURRENT)
    )
    assert raw_rows(plugin) == before


def test_many_rows_are_written(plugin, into_any):
    jobs = [make_job(OWN, "Job%s.gcode" % number) for number in range(120)]

    assert into_any("append", *jobs) == outcome(120)

    assert len(jobs_in_use(plugin)) == 120


# --- database file


# What the scheme versions after 8 added.
LATER_COLUMNS = {
    "pjh_printjobmodel": ("instanceName", "maintenanceReport"),
    "pjh_costmodel": ("electricityKwh", "costSource", "sparePartsCost"),
}


def make_older(version=8):
    """Statements that turn a database file into one of an older scheme version."""
    drops = [
        "ALTER TABLE %s DROP COLUMN %s" % (table, column)
        for table, columns in LATER_COLUMNS.items()
        for column in columns
    ]
    return [*TEMPERATURES_AS_TEXT, *drops] + [
        "UPDATE pjh_pluginmetadatamodel SET value = '%s'" % version
    ]


def test_replace_upgrades_an_older_file(plugin, database_file):
    store(plugin, make_job(OWN, "Old.gcode"))
    path = database_file(make_job(None, "FromFile.gcode"), statements=make_older())
    with open(path, "rb") as upload:
        uploaded = upload.read()

    result = plugin._databaseManager.restoreFromSQLiteFile(path, "replace")

    assert result == outcome(1)
    assert jobs_in_use(plugin) == [(OWN, "FromFile.gcode")]
    assert {row.sensorValue for row in TemperatureModel.select()} == {60.0}
    metaData = plugin._databaseManager.loadDatabaseMetaInformations()
    assert metaData["localSchemeVersion"] == CURRENT
    store(plugin, make_job(OWN, "Later.gcode"))
    with open(path, "rb") as upload:
        assert upload.read() == uploaded


def test_append_does_not_upgrade_an_older_file(plugin, database_file):
    store(plugin, make_job(OWN))
    before = raw_rows(plugin)
    path = database_file(make_job(None, "FromFile.gcode"), statements=make_older())

    result = plugin._databaseManager.restoreFromSQLiteFile(path, "append")

    assert result == refusal(
        "The file has database scheme version 8, but Append needs version %s. Replace "
        "upgrades older files." % CURRENT
    )
    assert raw_rows(plugin) == before


def write(path, content):
    with open(path, "wb") as upload:
        upload.write(content)


def damage(path):
    with open(path, "r+b") as upload:
        upload.seek(4096)
        upload.write(b"\xff" * 8192)


NO_DATABASE = "The file is no SQLite database, or it is damaged."
FOREIGN = "The file is no database of PrintJobHistoryExtended."


@pytest.mark.parametrize("mode", ["append", "replace"])
@pytest.mark.parametrize(
    "change, errorMessage",
    [
        (lambda path: write(path, b"no database " * 100), NO_DATABASE),
        (damage, NO_DATABASE),
        (lambda path: write(path, b""), FOREIGN),
        ("DROP TABLE pjh_printjobmodel", FOREIGN),
        ("DROP TABLE pjh_pluginmetadatamodel", FOREIGN),
        ("DROP TABLE pjh_costmodel", FOREIGN),
        ("ALTER TABLE pjh_printjobmodel DROP COLUMN maintenanceReport", FOREIGN),
        ("DELETE FROM pjh_pluginmetadatamodel", FOREIGN),
        ("UPDATE pjh_pluginmetadatamodel SET value = 'x'", FOREIGN),
        ("UPDATE pjh_pluginmetadatamodel SET value = '0'", FOREIGN),
        (
            "UPDATE pjh_pluginmetadatamodel SET value = %s" % (CURRENT + 1),
            "The file has database scheme version %s, but this plugin only knows version "
            "%s. Update the plugin first." % (CURRENT + 1, CURRENT),
        ),
    ],
)
def test_unsuitable_files_are_refused(plugin, database_file, mode, change, errorMessage):
    store(plugin, make_job(OWN))
    before = raw_rows(plugin)
    path = database_file(make_job(OWN, "FromFile.gcode"))
    if callable(change):
        change(path)
    else:
        with closing(sqlite3.connect(path)) as upload:
            upload.execute(change)
            upload.commit()

    result = plugin._databaseManager.restoreFromSQLiteFile(path, mode)

    assert result == refusal(errorMessage)
    assert raw_rows(plugin) == before


def test_a_file_that_cannot_be_upgraded_changes_nothing(plugin, database_file):
    store(plugin, make_job(OWN))
    before = raw_rows(plugin)
    # The cost table is there since version 7, which makes it.
    path = database_file(make_job(None), statements=make_older(version=6))

    result = plugin._databaseManager.restoreFromSQLiteFile(path, "replace")

    assert result == refusal(FAILED)
    assert raw_rows(plugin) == before


def test_replace_gives_up_on_a_database_that_stays_busy(plugin, local, db_file):
    store(plugin, make_job(OWN))
    before = raw_rows(plugin)
    with closing(sqlite3.connect(local.fileLocation)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        with mock.patch.object(databaseModule, "COPY_TIMEOUT", 0):
            result = db_file("replace", make_job(OWN, "New.gcode"))
        writer.rollback()

    assert result == refusal(FAILED)
    assert raw_rows(plugin) == before


def test_no_copy_of_the_uploaded_file_stays(plugin, db_file, tmp_path):
    folder = tmp_path / "temp"
    folder.mkdir()
    with mock.patch.object(databaseModule.tempfile, "tempdir", str(folder)):
        assert db_file("replace", make_job(OWN))["success"]
        assert db_file("append", make_job(OWN))["success"]

    assert os.listdir(folder) == []


@pytest.mark.parametrize("mode", ["append", "replace"])
def test_a_database_file_is_only_for_the_local_database(plugin, external, db_file, mode):
    use(plugin, external)

    result = db_file(mode, make_job(OWN))

    assert result == refusal(
        "A database file can only be imported into the local database."
    )
    assert jobs_in_use(plugin) == []


# --- dump


@pytest.fixture
def import_text(plugin, external):
    """Import the text of a dump into the external database, which is in use."""
    use(plugin, external)
    store(plugin, make_job(OWN), make_job(OTHER))
    return lambda text, mode="replace": plugin._databaseManager.importMySQLDatabaseDump(
        text, mode
    )


@pytest.mark.parametrize("mode", ["append", "replace"])
@pytest.mark.parametrize(
    "cut",
    [
        lambda text: text[: text.rindex("VALUES") + 9],
        lambda text: text[: text.rindex("\nINSERT")],
        lambda text: text[: text.rindex("SET SESSION")],
        lambda text: text[:-1],
        lambda text: text[: text.index("DROP TABLE IF EXISTS `pjh_costmodel`")],
        # Cut off within a text, right after a semicolon.
        lambda text: text[: text.rindex("semi;colon") + 5],
        # Without the lines that switch off the checks, as older versions wrote it.
        lambda text: text[: text.index("CREATE TABLE `pjh_costmodel`")].replace(
            "\n".join(SQLDump.OPENING), "SET NAMES utf8mb4;"
        ),
    ],
)
def test_a_dump_that_was_cut_off_is_refused(plugin, import_text, mode, cut):
    before = raw_rows(plugin)
    text = dump_of(*rows_of(make_job(OWN, "a.gcode"), make_job(OWN, "semi;colon")))

    assert import_text(cut(text), mode) == refusal(INCOMPLETE)

    assert raw_rows(plugin) == before


def test_a_dump_of_an_older_version_is_read(plugin, import_text):
    text = dump_of(*rows_of(make_job(OWN, "New.gcode")))
    text = text.replace("\n".join(SQLDump.OPENING), "SET NAMES utf8mb4;")
    text = text.replace(SQLDump.CLOSING, "")

    assert import_text(text) == outcome(1)


@pytest.mark.parametrize(
    "text",
    [
        "a;\u2028b\x85c\x0b\x0c\x1cd",
        "tab\t line\r\nbreak\n\\n",
        "it's \"quoted\" ''twice'' \\' \\\\",
        "'); DROP TABLE pjh_printjobmodel; -- ",
        "NULL",
        "Käse 🖨 %s ",
        "\0\x1a",
        "",
    ],
)
def test_texts_survive_a_dump(plugin, import_text, text):
    job = make_job(OWN, "New.gcode", noteText=text, slicerSettingsAsText=text * 3)

    assert import_text(dump_of(*rows_of(job))) == outcome(1)

    (stored,) = PrintJobModel.select().where(PrintJobModel.fileName == "New.gcode")
    assert (stored.noteText, stored.slicerSettingsAsText) == (text, text * 3)


def test_values_survive_a_dump(plugin, import_text):
    job = make_job(OWN, "New.gcode", fileSize=0, printEndDateTime=None)
    job.getCosts().withDefaultSpoolValues = True
    job.getCosts().printerCost = -1.5e-07

    assert import_text(dump_of(*rows_of(job))) == outcome(1)

    stored = PrintJobModel.get(PrintJobModel.fileName == "New.gcode")
    assert (stored.fileSize, stored.printEndDateTime) == (0, None)
    assert (stored.printStartDateTime, stored.duration) == (START, 90)
    costs = stored.getCosts()
    assert (costs.withDefaultSpoolValues, costs.printerCost) == (True, -1.5e-07)
    assert (costs.totalCosts, costs.electricityCost) == (1.25, None)


def test_a_dump_saved_with_windows_line_ends_is_read(plugin, import_text):
    text = dump_of(*rows_of(make_job(OWN, "New.gcode")))

    assert import_text(text.replace("\n", "\r\n") + "\r\n") == outcome(1)


@pytest.mark.parametrize(
    "text, errorMessage",
    [
        ("", "The file is no SQL dump of PrintJobHistoryExtended."),
        (
            "-- SpoolManager MySQL dump\n",
            "The file is no SQL dump of PrintJobHistoryExtended.",
        ),
        (
            dump_of(schemeVersion=CURRENT - 1),
            "The dump has database scheme version %s, but this plugin needs version %s. "
            "Export and import with the same version of the plugin."
            % (CURRENT - 1, CURRENT),
        ),
        (
            dump_of().replace(SQLDump.SCHEME_VERSION, "-- "),
            "The dump does not tell its database scheme version.",
        ),
        (dump_of(), "The file holds no print jobs."),
    ],
)
@pytest.mark.parametrize("mode", ["append", "replace"])
def test_unsuitable_dumps_are_refused(plugin, import_text, mode, text, errorMessage):
    before = raw_rows(plugin)

    assert import_text(text, mode) == refusal(errorMessage)

    assert raw_rows(plugin) == before


JOBS = "`pjh_printjobmodel`"


@pytest.mark.parametrize(
    "statement",
    [
        "DROP TABLE pjh_printjobmodel;",
        "DROP TABLE IF EXISTS `users`;",
        "CREATE TABLE `users` (id INT);",
        "DELETE FROM `pjh_printjobmodel`;",
        "SET GLOBAL foreign_key_checks = 0;",
        "INSERT INTO `users` (`databaseId`) VALUES (1);",
        "INSERT INTO " + JOBS + " (`databaseId`, `unknown`) VALUES (1, 2);",
        "INSERT INTO " + JOBS + " (`databaseId`, `databaseId`) VALUES (1, 2);",
        "INSERT INTO " + JOBS + " (`fileName`) VALUES ('no id');",
        "INSERT INTO " + JOBS + " (`databaseId`, `fileName`) VALUES (1);",
        "INSERT INTO " + JOBS + " (`databaseId`, `fileName`) VALUES (1, 'a', 'b');",
        "INSERT INTO " + JOBS + " (`databaseId`, `fileName`) VALUES (1, SLEEP(9));",
        "INSERT INTO " + JOBS + " (`databaseId`, `fileName`) VALUES (1, 'a'); --');",
        "INSERT INTO " + JOBS + " (`databaseId`, `fileName`) VALUES (1, 0x41);",
        "INSERT INTO " + JOBS + " (`databaseId`, `fileName`) VALUES (1, nan);",
        "INSERT INTO " + JOBS + " (`databaseId`, `fileName`) VALUES (1, 'a',);",
        "INSERT INTO " + JOBS + " (`databaseId`) VALUES (1), (2);",
        "INSERT INTO "
        + JOBS
        + " (`databaseId`) VALUES (1) ON DUPLICATE KEY UPDATE a=(1);",
        "INSERT INTO " + JOBS + " (`databaseId`) SELECT 1;",
    ],
)
def test_statements_the_plugin_does_not_write_are_refused(plugin, import_text, statement):
    before = raw_rows(plugin)
    text = dump_of(*rows_of(make_job(OWN, "New.gcode")))
    line = text[: text.index("DROP TABLE IF EXISTS `pjh_costmodel`")].count("\n") + 1
    text = text.replace(
        "DROP TABLE IF EXISTS `pjh_costmodel`;",
        statement + "\nDROP TABLE IF EXISTS `pjh_costmodel`;",
    )

    assert import_text(text) == refusal(
        "Line %s of the dump is none the plugin writes. Export it again." % line
    )

    assert raw_rows(plugin) == before


def test_a_dump_is_only_for_the_external_database(plugin, dump):
    assert dump("replace", make_job(OWN)) == refusal(
        "A SQL dump can only be imported into an external MySQL / MariaDB database."
    )
    assert jobs_in_use(plugin) == []


@pytest.mark.skipif(
    "PJHE_TEST_MYSQL" not in os.environ, reason="the dump needs a MySQL server"
)
def test_an_exported_dump_can_be_imported(plugin, external):
    use(plugin, external)
    note = "a;\u2028b\x85c\r\n'\"\\ \0 🖨"
    jobs = [make_job(OWN, noteText=note), make_job(OTHER)]
    store(plugin, *jobs, make_job(OWN, "Second.gcode"))
    before = jobs_in_use(plugin)
    theirs = raw_rows(plugin, OTHER)
    text = plugin._databaseManager.exportMySQLDatabaseDump()["dump"]
    store(plugin, make_job(OWN, "Later.gcode"))
    load = plugin._databaseManager.importMySQLDatabaseDump

    assert load(text, "replace") == outcome(2, otherInstance=1)
    assert jobs_in_use(plugin) == before
    assert raw_rows(plugin, OTHER) == theirs
    assert note in [job.noteText for job in PrintJobModel.select()]
    assert load(text, "append") == outcome(0, existing=3)
