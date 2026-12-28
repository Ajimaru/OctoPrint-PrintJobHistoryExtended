"""A real plugin instance on a throw-away database, for tests of the API and the
plugin."""

# pylint: disable=protected-access,redefined-outer-name

import inspect
import json
import logging
import os
import threading
from contextlib import contextmanager
from unittest import mock
from urllib.parse import urlsplit

import flask
import pytest
from peewee import InterfaceError, MySQLDatabase, OperationalError, SqliteDatabase

from octoprint_PrintJobHistoryExtended import PrintJobHistoryExtendedPlugin
from octoprint_PrintJobHistoryExtended.common import StringUtils
from octoprint_PrintJobHistoryExtended.DatabaseManager import DatabaseManager
from octoprint_PrintJobHistoryExtended.models.CostModel import CostModel
from octoprint_PrintJobHistoryExtended.models.FilamentModel import FilamentModel
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel
from octoprint_PrintJobHistoryExtended.models.TemperatureModel import TemperatureModel

PRINTER_BUSY = (
    "is_printing",
    "is_paused",
    "is_pausing",
    "is_resuming",
    "is_cancelling",
    "is_finishing",
)
PACKAGE_FOLDER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FakeSettings:
    """Dict-backed stand-in for OctoPrint's plugin settings, nested paths included."""

    def __init__(self, defaults, global_values, base_folder):
        self.values = dict(defaults)
        self.global_values = global_values
        self.base_folder = base_folder
        self.saved = 0

    @staticmethod
    def _walk(node, path):
        for key in path:
            if not isinstance(node, dict) or key not in node:
                return None
            node = node[key]
        return node

    def get(self, path, *args, **kwargs):
        return self._walk(self.values, path)

    def set(self, path, value, *args, **kwargs):
        node = self.values
        for key in path[:-1]:
            node = node.setdefault(key, {})
        node[path[-1]] = value

    def get_boolean(self, path, *args, **kwargs):
        return bool(self.get(path))

    def get_int(self, path, *args, **kwargs):
        value = self.get(path)
        return None if value in (None, "") else int(value)

    def set_boolean(self, path, value, *args, **kwargs):
        self.set(path, bool(value))

    def remove(self, path, *args, **kwargs):
        node = self._walk(self.values, path[:-1]) if len(path) > 1 else self.values
        if isinstance(node, dict):
            node.pop(path[-1], None)

    def save(self, *args, **kwargs):
        self.saved += 1

    def global_get(self, path, *args, **kwargs):
        return self._walk(self.global_values, path)

    def getBaseFolder(self, name, *args, **kwargs):
        folder = os.path.join(self.base_folder, name)
        os.makedirs(folder, exist_ok=True)
        return folder


@pytest.fixture
def plugin(tmp_path):
    instance = PrintJobHistoryExtendedPlugin()
    instance._identifier = "PrintJobHistoryExtended"
    instance._plugin_version = "1.0.0"
    instance._plugin_name = "PrintJobHistoryExtended"
    instance._logger = logging.getLogger("test.PrintJobHistoryExtended")
    instance._settings = FakeSettings(
        instance.get_settings_defaults(),
        {
            "appearance": {"name": "Workshop"},
            "server": {"uploads": {"pathSuffix": "path", "nameSuffix": "name"}},
        },
        str(tmp_path / "octoprint"),
    )
    instance._data_folder = str(tmp_path / "data")
    os.makedirs(instance._data_folder)
    instance._basefolder = PACKAGE_FOLDER
    instance._plugin_manager = mock.Mock(plugins={})
    instance._plugin_manager.get_plugin_info.return_value = None
    instance._file_manager = mock.Mock()
    instance._printer = mock.Mock()
    for state in PRINTER_BUSY:
        getattr(instance._printer, state).return_value = False
    instance.initialize()
    yield instance
    instance._databaseManager.closeDatabase()


@pytest.fixture
def save_settings(plugin):
    """Save values in the settings dialog."""

    def store(instance, values):
        instance._settings.values.update(values)

    def save(**data):
        with mock.patch("octoprint.plugin.SettingsPlugin.on_settings_save", store):
            plugin.on_settings_save(data)

    return save


@pytest.fixture
def request_context():
    """Run route handlers inside a Flask request built from method, path, query and
    json."""
    app = flask.Flask(__name__)
    # The report templates link the job snapshots through the plugin's blueprint.
    app.add_url_rule(
        "/plugin/PrintJobHistoryExtended/printJobSnapshot/<snapshotFilename>",
        endpoint="plugin.PrintJobHistoryExtended.get_snapshot",
        view_func=lambda snapshotFilename: "",
    )

    def enter(method="GET", query=None, json_body=None, data=None, path="/"):
        return app.test_request_context(
            path, method=method, query_string=query, json=json_body, data=data
        )

    return enter


def route(handler):
    """The handler without its permission decorators."""
    return inspect.unwrap(handler)


def response_json(response):
    if isinstance(response, tuple):
        response = response[0]
    return json.loads(response.get_data(as_text=True))


@pytest.fixture
def store_job(plugin):
    """Store a print job in the plugin's database; returns its id."""

    def store(**kwargs):
        return store_print_job(plugin, **kwargs)

    return store


def store_print_job(
    plugin,
    fileName="Benchy.gcode",
    start="12.03.2024 14:45",
    end="12.03.2024 16:15",
    status="success",
    tools=("tool0",),
    temperatures=(("bed", 60.0),),
    costs=None,
):
    """Persist a print job with a total and per-tool filament entry; returns its id."""
    printJob = PrintJobModel()
    printJob.fileName = fileName
    printJob.filePathName = fileName
    printJob.fileOrigin = "local"
    printJob.fileSize = 1234
    printJob.userName = "tester"
    printJob.printStartDateTime = StringUtils.transformToDateTimeOrNone(start)
    printJob.printEndDateTime = StringUtils.transformToDateTimeOrNone(end)
    printJob.duration = int(
        (printJob.printEndDateTime - printJob.printStartDateTime).total_seconds()
    )
    printJob.printStatusResult = status
    printJob.noteText = "note for " + fileName
    printJob.noteHtml = "<p>note for %s</p>" % fileName
    total = FilamentModel()
    total.toolId = "total"
    total.usedLength = 1000.0 * len(tools)
    total.usedWeight = 3.0 * len(tools)
    printJob.addFilamentModel(total)
    for toolId in tools:
        filament = FilamentModel()
        filament.toolId = toolId
        filament.spoolName = "Spool " + toolId
        filament.material = "PLA"
        filament.usedLength = 1000.0
        filament.usedWeight = 3.0
        filament.spoolCost = 20.0
        filament.spoolCostUnit = "€"
        printJob.addFilamentModel(filament)
    for sensorName, value in temperatures:
        temperature = TemperatureModel()
        temperature.sensorName = sensorName
        temperature.sensorValue = value
        printJob.addTemperatureModel(temperature)
    if costs is not None:
        printJob.setCosts(CostModel(totalCosts=costs))
    return plugin._databaseManager.insertPrintJob(printJob)


@pytest.fixture
def fail(monkeypatch):
    """Let the database server answer the first calls of a model's method with an error;
    tells how often it was called."""
    # The package offers the class under the name of its module.
    databaseModule = inspect.getmodule(DatabaseManager)
    monkeypatch.setattr(databaseModule, "TRANSACTION_PAUSE_SECONDS", 0)

    @contextmanager
    def fail_first(model, method, code=1213, times=1):
        original = getattr(model, method)
        calls = []

        def call(*args, **kwargs):
            calls.append(method)
            if len(calls) <= times:
                raise OperationalError(code, "try restarting transaction")
            return original(*args, **kwargs)

        with mock.patch.object(model, method, call):
            yield calls

    return fail_first


def use_database(plugin, settings):
    """Make a database the one in use."""
    plugin._databaseManager.assignNewDatabaseSettings(settings)
    assert plugin._databaseManager.connectToDatabase()


# Temperatures were texts up to scheme 12. SQLite can only change that in a new table.
TEMPERATURES_AS_TEXT = [
    "ALTER TABLE pjh_temperaturemodel RENAME TO pjh_temperaturemodel_new",
    'CREATE TABLE "pjh_temperaturemodel" ("databaseId" INTEGER NOT NULL PRIMARY KEY, '
    '"created" DATETIME NOT NULL, "printJob_id" INTEGER NOT NULL, '
    '"sensorName" VARCHAR(255) NOT NULL, "sensorValue" VARCHAR(255) NOT NULL, '
    'FOREIGN KEY ("printJob_id") REFERENCES "pjh_printjobmodel" ("databaseId") '
    "ON DELETE CASCADE)",
    "INSERT INTO pjh_temperaturemodel SELECT databaseId, created, printJob_id, "
    "sensorName, COALESCE(sensorValue, '-') FROM pjh_temperaturemodel_new",
    "DROP TABLE pjh_temperaturemodel_new",
    'CREATE INDEX "temperaturemodel_printJob_id" '
    'ON "pjh_temperaturemodel" ("printJob_id")',
]


def make_scheme_12(database):
    """Turn a database into one of scheme version 12."""
    statements = TEMPERATURES_AS_TEXT
    if isinstance(database, MySQLDatabase):
        statements = [
            "UPDATE pjh_temperaturemodel SET sensorValue = 0 WHERE sensorValue IS NULL",
            "ALTER TABLE pjh_temperaturemodel MODIFY sensorValue VARCHAR(255) NOT NULL",
        ]
    for statement in statements:
        database.execute_sql(statement)
    database.execute_sql("UPDATE pjh_pluginmetadatamodel SET value = '12'")


@pytest.fixture
def local(plugin):
    return plugin._databaseManager.getDatabaseSettings()


@pytest.fixture
def external(plugin, tmp_path, local):
    """An empty external database, not in use yet.

    It is a second SQLite file. With PJHE_TEST_MYSQL set to
    mysql://user:password@host:port/database it is that server; its tables are dropped.
    """
    manager = plugin._databaseManager
    settings = DatabaseManager.DatabaseSettings()
    settings.useExternal = True
    settings.type = "mysql"
    settings.fileLocation = local.fileLocation
    server = urlsplit(os.environ.get("PJHE_TEST_MYSQL", ""))
    if server.hostname:
        settings.host, settings.port = server.hostname, server.port
        settings.user, settings.password = server.username, server.password
        settings.name = server.path.lstrip("/")
    else:
        build = manager._buildDatabaseConnection

        def build_from_files(databaseSettings=None, pooled=True):
            wanted = databaseSettings or manager._databaseSettings
            if wanted.useExternal:
                return SqliteDatabase(str(tmp_path / "ext.db"), check_same_thread=False)
            return build(databaseSettings, pooled)

        manager._buildDatabaseConnection = build_from_files
    use_database(plugin, settings)
    # MySQL compares names without regard to case, SQLite has to be told to.
    collation = None if server.hostname else "NOCASE"
    with mock.patch.object(PrintJobModel.instanceName, "collation", collation):
        manager._createDatabaseTables()
    use_database(plugin, local)
    return settings


class CutConnection:
    """Breaks the connection of one thread to the database when it sends a statement.

    Until that connection is closed everything else on it fails as well, with the error
    PyMySQL gives then. With a MySQL server the connection is killed there.
    """

    def __init__(self, manager, statement, stored, onCut):
        self.database = manager.getDatabase()
        self.settings = manager.getDatabaseSettings()
        self.connect = manager._buildDatabaseConnection
        self.statement = statement
        self.stored = stored
        self.onCut = onCut
        self.isReal = isinstance(self.database, MySQLDatabase)
        self.thread = threading.get_ident()
        self.isCut = False
        self.isDead = False

    def _kill(self):
        connectionId = self.database.connection().thread_id()
        killer = self.connect(self.settings, pooled=False)
        with killer.connection_context():
            killer.execute_sql("KILL %d" % connectionId)

    def send(self, original, name):
        def send(*args, **kwargs):
            if threading.get_ident() != self.thread:
                return original(*args, **kwargs)
            if self.isDead:
                raise InterfaceError(0, "")
            statement = args[0] if name == "execute_sql" else name.upper()
            if self.isCut or not statement.replace("`", '"').startswith(self.statement):
                return original(*args, **kwargs)
            self.isCut = True
            if self.stored:
                original(*args, **kwargs)
            if self.isReal:
                self._kill()
                self.onCut()
                if not self.stored:
                    return original(*args, **kwargs)
            else:
                self.isDead = True
                self.onCut()
            raise OperationalError(2013, "Lost connection to MySQL server during query")

        return send

    def close(self, original):
        def close(*args, **kwargs):
            if threading.get_ident() == self.thread:
                self.isDead = False
            return original(*args, **kwargs)

        return close


@pytest.fixture
def cut_connection(plugin):
    """Break the connection to the database in use at a statement; with stored=True the
    server still carries it out, only its answer is lost. onCut() is called then."""

    @contextmanager
    def cut_at(statement, stored=False, onCut=lambda: None):
        database = plugin._databaseManager.getDatabase()
        cut = CutConnection(plugin._databaseManager, statement, stored, onCut)
        senders = {
            name: cut.send(getattr(database, name), name)
            for name in ("begin", "execute_sql", "commit", "rollback")
        }
        with mock.patch.multiple(database, close=cut.close(database.close), **senders):
            yield cut
        assert cut.isCut, "nothing sent " + statement

    return cut_at


@pytest.fixture
def server_is_gone(plugin, monkeypatch):
    """The server refuses the next connections; each time a function can be called."""
    databaseModule = inspect.getmodule(DatabaseManager)
    monkeypatch.setattr(databaseModule, "RECONNECT_PAUSE_SECONDS", 0.01)

    @contextmanager
    def refuse(times, onRefusal=lambda: None):
        database = plugin._databaseManager.getDatabase()
        connect = database.connect
        refused = []

        def call(*args, **kwargs):
            if len(refused) == times:
                return connect(*args, **kwargs)
            refused.append(2003)
            onRefusal()
            raise OperationalError(2003, "Can't connect to MySQL server on 'db.local'")

        with mock.patch.object(database, "connect", call):
            yield refused

    return refuse
