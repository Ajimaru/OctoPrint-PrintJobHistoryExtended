"""Reconnecting when the database settings are saved, without a restart."""

# pylint: disable=protected-access,redefined-outer-name

import logging
from unittest import mock

import pytest

from octoprint_PrintJobHistoryExtended.WrappedLoggingHandler import WrappedLoggingHandler

EXTERNAL = {
    "useExternal": True,
    "databaseType": "mysql",
    "databaseHost": "db.local",
    "databasePort": 3306,
    "databaseName": "history",
    "databaseUser": "printer",
    "databasePassword": "first-password",
}


@pytest.fixture
def reconnect(plugin):
    """Stand-in for opening the database, which would need a server."""
    manager = plugin._databaseManager
    with mock.patch.object(manager, "closeDatabase"):
        with mock.patch.object(manager, "initDatabase") as initDatabase:
            yield initDatabase


@pytest.fixture
def external(save_settings, reconnect):
    """The settings of an external database are saved and in use."""
    save_settings(**EXTERNAL)
    reconnect.reset_mock()


@pytest.mark.usefixtures("external")
def test_a_new_password_alone_reconnects(save_settings, reconnect, caplog):
    with caplog.at_level(logging.DEBUG):
        save_settings(databasePassword="second-password")

    reconnect.assert_called_once()
    databaseSettings = reconnect.call_args[0][2]
    assert databaseSettings.password == "second-password"
    assert "reconnecting" in caplog.text
    assert "-password" not in caplog.text


@pytest.mark.usefixtures("external")
@pytest.mark.parametrize("field", sorted(set(EXTERNAL) - {"databasePassword"}))
def test_every_other_field_still_reconnects(save_settings, reconnect, field):
    changed = {"useExternal": False, "databaseType": "other", "databasePort": 3307}

    save_settings(**{field: changed.get(field, "changed")})

    reconnect.assert_called_once()


@pytest.mark.usefixtures("external")
def test_saving_the_same_settings_keeps_the_connection(save_settings, reconnect):
    save_settings(**EXTERNAL)
    save_settings(currencySymbol="$")

    reconnect.assert_not_called()


def test_unused_external_settings_keep_the_local_database_open(save_settings, reconnect):
    save_settings(**dict(EXTERNAL, useExternal=False))

    reconnect.assert_not_called()


@pytest.fixture
def sql_logger(plugin):
    """Peewee's logger with the handler of another plugin; as it was afterwards."""
    logger = logging.getLogger("peewee")
    handlers = list(logger.handlers)
    foreign = logging.NullHandler()
    logger.addHandler(foreign)
    yield logger, foreign
    plugin._databaseManager.showSQLLogging(False)
    logger.handlers = handlers


def test_each_statement_is_logged_once_after_reconnects(plugin, sql_logger, tmp_path):
    logger, foreign = sql_logger
    manager = plugin._databaseManager
    for _ in range(3):
        manager.closeDatabase()
        manager.initDatabase(str(tmp_path / "data"), mock.Mock())
    manager.showSQLLogging(True)

    with mock.patch.object(manager._sqlLogger, "debug") as log:
        manager.getDatabase().execute_sql("SELECT 42")

    assert [call.args[0] for call in log.call_args_list] == ["('SELECT 42', None)"]
    assert foreign in logger.handlers
    assert sum(isinstance(h, WrappedLoggingHandler) for h in logger.handlers) == 1


@pytest.mark.usefixtures("sql_logger")
@pytest.mark.parametrize(
    "enabled, level", [(True, logging.DEBUG), (False, logging.ERROR)]
)
def test_a_reconnect_keeps_sql_logging_as_it_was_last_set(
    plugin, tmp_path, enabled, level
):
    manager = plugin._databaseManager
    manager.showSQLLogging(not enabled)
    manager.showSQLLogging(enabled)

    manager.closeDatabase()
    manager.initDatabase(str(tmp_path / "data"), mock.Mock())

    assert manager._sqlLogger.level == level
    assert logging.getLogger("peewee").level == level
