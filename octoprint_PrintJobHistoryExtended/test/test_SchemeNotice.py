"""The browser is told that the external database waits for its scheme upgrade.

With PJHE_TEST_MYSQL set the external database is on that server, see conftest.py.
"""

# pylint: disable=protected-access,redefined-outer-name

from unittest import mock

import pytest
from conftest import make_scheme_12, response_json, route, use_database
from peewee import OperationalError

from octoprint_PrintJobHistoryExtended import PrintJobHistoryExtendedPlugin
from octoprint_PrintJobHistoryExtended.api import PrintJobHistoryExtendedAPI

QUERY = {
    "from": 0,
    "to": 25,
    "sortColumn": "printStartDateTime",
    "sortOrder": "desc",
    "filterName": "all",
    "startDate": "",
    "endDate": "",
}


@pytest.fixture
def load_table(plugin, request_context):
    """Load the table like the browser does; returns whether it asks for an upgrade."""

    def load():
        handler = PrintJobHistoryExtendedPlugin.get_printjobhistoryextendedByQuery
        with mock.patch.object(PrintJobHistoryExtendedAPI, "Permissions"):
            with request_context(query=QUERY):
                return response_json(route(handler)(plugin))["schemeUpgradeNeeded"]

    return load


@pytest.fixture
def outdated(plugin, external):
    """Start with an external database of scheme 12; returns the database manager."""
    manager = plugin._databaseManager
    use_database(plugin, external)
    make_scheme_12(manager.getDatabase())
    manager.releaseThreadConnection()
    manager._createDatabase(False)
    return manager


def test_nothing_to_tell_about_a_current_database(plugin, external, load_table):
    assert load_table() is False
    use_database(plugin, external)
    plugin._databaseManager._createDatabase(False)
    assert load_table() is False


def test_the_table_asks_for_the_upgrade_until_it_is_done(outdated, load_table):
    assert load_table() is True
    assert load_table() is True

    assert outdated.upgradeDatabaseScheme()["success"] is True

    assert load_table() is False


def test_an_upgrade_by_another_instance_is_noticed(outdated, load_table, store_job):
    assert load_table() is True
    outdated._upgradeFrom12To13()

    assert load_table() is False

    # So a temperature that was not reported is stored again, too.
    databaseId = store_job(temperatures=(("bed", 60.0), ("tool0", None)))
    temperatures = outdated.loadPrintJob(databaseId).getTemperatureModels()
    assert [t.sensorValue for t in temperatures] == [60.0, None]


def test_a_current_database_is_not_asked_for_its_version(plugin):
    manager = plugin._databaseManager
    with mock.patch.object(manager, "_executeWithRetry") as execute:
        assert manager.isSchemeUpgradeNeeded() is False
    execute.assert_not_called()


def test_the_last_state_counts_while_the_version_cannot_be_read(outdated):
    gone = OperationalError(2003, "Can't connect")
    with mock.patch.object(outdated, "_executeWithRetry", side_effect=gone):
        assert outdated.isSchemeUpgradeNeeded() is True
