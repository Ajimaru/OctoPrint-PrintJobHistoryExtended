"""Database settings of an installation that never filled them in."""

import re
from pathlib import Path
from unittest import mock

import octoprint_PrintJobHistoryExtended as pluginModule

TEMPLATE = (
    Path(pluginModule.__file__).parent
    / "templates/PrintJobHistoryExtended_settings.jinja2"
)


def test_defaultTypeCanBeSelected(plugin):
    """Otherwise the browser picks another one and the first save stores that."""
    markup = TEMPLATE.read_text(encoding="utf-8")
    select = markup[markup.index("value: pluginSettings.databaseType") :]
    options = re.findall(r'<option value="([^"]+)"', select[: select.index("</select>")])

    assert plugin.get_settings_defaults()["databaseType"] in options


def test_emptyPortIsNotParsed(plugin):
    """OctoPrint logs a warning for every value that is not a number."""
    with mock.patch.object(plugin._settings, "get_int") as getInt:
        databaseSettings = plugin._buildDatabaseSettingsFromPluginSettings()

    assert databaseSettings.port == 3306
    getInt.assert_not_called()


def test_storedPortIsUsed(plugin):
    plugin._settings.set(["databasePort"], "3307")

    assert plugin._buildDatabaseSettingsFromPluginSettings().port == 3307
