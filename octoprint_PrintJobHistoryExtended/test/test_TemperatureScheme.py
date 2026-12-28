"""Temperatures are numbers since database scheme 13, before they were texts.

With PJHE_TEST_MYSQL set the tests with the external database run on that server, see
conftest.py.
"""

# pylint: disable=protected-access,redefined-outer-name

import csv
import io
import logging
from unittest import mock

import pytest
from conftest import make_scheme_12, use_database
from peewee import OperationalError, SqliteDatabase

from octoprint_PrintJobHistoryExtended.api import TransformPrintJob2JSON
from octoprint_PrintJobHistoryExtended.common import CSVExportImporter, StringUtils
from octoprint_PrintJobHistoryExtended.DatabaseManager import (
    CURRENT_DATABASE_SCHEME_VERSION,
    MODELS,
)
from octoprint_PrintJobHistoryExtended.models.PluginMetaDataModel import (
    PluginMetaDataModel,
)
from octoprint_PrintJobHistoryExtended.models.TemperatureModel import TemperatureModel

TABLE = "pjh_temperaturemodel"
# What a scheme 12 database can hold, and the number for it.
VALUES = [
    ("215.0", 215.0),
    ("60", 60.0),
    (" 61.5", 61.5),
    ("0.0", 0.0),
    ("-", None),
    ("", None),
    ("hot", None),
    ("nan", None),
]


@pytest.fixture
def scheme_12(plugin, store_job, external, request):
    """Put a scheme 12 database with VALUES into use; returns the id of its print job.

    The parameter is the database, "internal" or "external".
    """
    manager = plugin._databaseManager
    if request.param == "external":
        use_database(plugin, external)
    databaseId = store_job(temperatures=())
    database = manager.getDatabase()
    make_scheme_12(database)
    for number, (text, _) in enumerate(VALUES):
        database.execute_sql(
            "INSERT INTO %s (created, printJob_id, sensorName, sensorValue) "
            "VALUES (%s)" % (TABLE, ", ".join([database.param] * 4)),
            ("2026-12-28 10:00:0" + str(number), databaseId, "tool%d" % number, text),
        )
    manager.releaseThreadConnection()
    return databaseId


def raw_rows(plugin):
    database = plugin._databaseManager.getDatabase()
    cursor = database.execute_sql(
        "SELECT databaseId, created, printJob_id, sensorName, sensorValue FROM "
        + TABLE
        + " ORDER BY databaseId"
    )
    return [(row[0], str(row[1])[:19], *row[2:]) for row in cursor.fetchall()]


def scheme_version():
    return PluginMetaDataModel.get(
        PluginMetaDataModel.key == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
    ).value


both = pytest.mark.parametrize("scheme_12", ["internal", "external"], indirect=True)
in_external = pytest.mark.parametrize("scheme_12", ["external"], indirect=True)
in_internal = pytest.mark.parametrize("scheme_12", ["internal"], indirect=True)


@both
def test_the_texts_become_numbers(plugin, scheme_12, caplog):
    before = raw_rows(plugin)

    with caplog.at_level(logging.WARNING):
        result = plugin._databaseManager.upgradeDatabaseScheme()

    assert result["success"] is True
    assert result["schemeVersion"] == CURRENT_DATABASE_SCHEME_VERSION == 13
    after = raw_rows(plugin)
    # Only the value changed.
    assert [row[:4] for row in after] == [row[:4] for row in before]
    assert [row[4] for row in after] == [number for _, number in VALUES]
    # What was not a temperature is told, but not what stands for none.
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert sorted(warnings) == [
        "  '%s' is no temperature, left empty in 1 rows" % text for text in ("hot", "nan")
    ]


@both
def test_the_table_is_the_one_a_new_database_gets(plugin, scheme_12):
    plugin._databaseManager.upgradeDatabaseScheme()

    database = plugin._databaseManager.getDatabase()
    columns = {column.name: column for column in database.get_columns(TABLE)}
    assert list(columns) == [
        "databaseId",
        "created",
        "printJob_id",
        "sensorName",
        "sensorValue",
    ]
    assert columns["sensorValue"].null is True
    assert "CHAR" not in columns["sensorValue"].data_type.upper()
    assert not any(columns[name].null for name in columns if name != "sensorValue")
    assert [
        index.columns for index in database.get_indexes(TABLE) if not index.unique
    ] == [["printJob_id"]]
    (foreignKey,) = database.get_foreign_keys(TABLE)
    assert (foreignKey.column, foreignKey.dest_table) == (
        "printJob_id",
        "pjh_printjobmodel",
    )
    assert TABLE + "_old" not in database.get_tables()


@in_internal
def test_the_sql_of_the_table_matches_the_model(plugin, scheme_12):
    plugin._databaseManager.upgradeDatabaseScheme()
    fresh = SqliteDatabase(":memory:")
    with fresh.bind_ctx(MODELS):
        fresh.create_tables(MODELS)

    def statements(database):
        cursor = database.execute_sql(
            "SELECT sql FROM sqlite_master WHERE tbl_name = ? ORDER BY name", (TABLE,)
        )
        return [" ".join(sql.split()) for (sql,) in cursor.fetchall()]

    assert statements(plugin._databaseManager.getDatabase()) == statements(fresh)


@both
def test_a_second_run_changes_nothing(plugin, scheme_12):
    manager = plugin._databaseManager
    manager.upgradeDatabaseScheme()
    before = raw_rows(plugin)

    # As if the version could not be written the first time.
    PluginMetaDataModel.update(value="12").execute()
    manager._upgradeFrom12To13()

    assert raw_rows(plugin) == before
    assert scheme_version() == "13"


@in_internal
@pytest.mark.parametrize("statement", ["CREATE TABLE", "INSERT", "DROP", "CREATE INDEX"])
def test_an_upgrade_that_breaks_off_leaves_the_file_as_it_was(
    plugin, scheme_12, statement
):
    database = plugin._databaseManager.getDatabase()
    before = raw_rows(plugin)
    execute = database.execute_sql

    def break_off(sql, *args, **kwargs):
        if sql.startswith(statement):
            raise OperationalError("disk I/O error")
        return execute(sql, *args, **kwargs)

    with mock.patch.object(database, "execute_sql", break_off):
        result = plugin._databaseManager.upgradeDatabaseScheme()

    assert result["success"] is False
    assert raw_rows(plugin) == before
    assert scheme_version() == "12"
    assert plugin._databaseManager.upgradeDatabaseScheme()["success"] is True


@in_external
def test_a_job_is_stored_before_the_upgrade(plugin, scheme_12, store_job):
    # The plugin is updated first, the shared database once someone clicks the button.
    manager = plugin._databaseManager
    manager._createDatabase(False)
    assert manager.isSchemeUpgradeNeeded()

    databaseId = store_job(temperatures=(("bed", 60.0), ("tool0", None)))

    def temperatures(ofJob):
        return {
            t.sensorName: t.sensorValue
            for t in manager.loadPrintJob(ofJob).getTemperatureModels()
        }

    # The old column takes no empty value, so that row is left out instead of the job.
    assert temperatures(databaseId) == {"bed": 60.0}
    assert list(temperatures(scheme_12).values()) == [number for _, number in VALUES]

    assert manager.upgradeDatabaseScheme()["success"] is True
    later = store_job(temperatures=(("bed", 60.0), ("tool0", None)))
    assert temperatures(databaseId) == {"bed": 60.0}
    assert temperatures(later) == {"bed": 60.0, "tool0": None}


@pytest.mark.parametrize("value", ["-", "", "hot", "nan", float("inf"), None])
def test_what_is_no_temperature_never_stops_a_job(plugin, store_job, value):
    databaseId = store_job(temperatures=(("bed", value), ("tool0", "205")))

    printJob = plugin._databaseManager.loadPrintJob(databaseId)

    assert [t.sensorValue for t in printJob.getTemperatureModels()] == [None, 205.0]


@pytest.mark.parametrize(
    "value, text",
    [(215.0, "215.0"), (60.5, "60.5"), ("205", "205.0"), (0.0, "0.0")]
    + [(nothing, "-") for nothing in (None, "", "-")],
)
def test_the_text_of_a_temperature(value, text):
    assert StringUtils.temperatureToText(value) == text


def test_browser_reports_and_csv_get_the_same_texts_as_before(plugin, store_job):
    databaseId = store_job(temperatures=(("bed", 60.0), ("tool0", None)))
    manager = plugin._databaseManager

    asJson = TransformPrintJob2JSON.transformPrintJobModel(
        manager.loadPrintJob(databaseId), None
    )
    assert asJson["temperatureModels"] == [
        {"sensorName": "bed", "sensorValue": "60.0"},
        {"sensorName": "tool0", "sensorValue": "-"},
    ]

    text = "".join(CSVExportImporter.transform2CSV([manager.loadPrintJob(databaseId)]))
    (row,) = csv.DictReader(io.StringIO(text))
    assert row[CSVExportImporter.COLUMN_TEMPERATURES] == "bed:60.0 tool0:- "


def test_the_column_takes_a_job_without_a_temperature():
    assert TemperatureModel.sensorValue.null is True
