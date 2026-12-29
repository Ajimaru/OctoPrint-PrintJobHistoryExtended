"""Database settings of an installation that never filled them in."""

from unittest import mock


def test_emptyPortIsNotParsed(plugin):
    """OctoPrint logs a warning for every value that is not a number."""
    with mock.patch.object(plugin._settings, "get_int") as getInt:
        databaseSettings = plugin._buildDatabaseSettingsFromPluginSettings()

    assert databaseSettings.port == 3306
    getInt.assert_not_called()


def test_storedPortIsUsed(plugin):
    plugin._settings.set(["databasePort"], "3307")

    assert plugin._buildDatabaseSettingsFromPluginSettings().port == 3307
