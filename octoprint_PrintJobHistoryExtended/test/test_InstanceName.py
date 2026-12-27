"""The instance name, which tells the print jobs of several OctoPrints apart."""

# pylint: disable=protected-access

from unittest import mock

import pytest


def save(plugin, **data):
    def store(instance, values):
        instance._settings.values.update(values)

    with mock.patch("octoprint.plugin.SettingsPlugin.on_settings_save", store):
        plugin.on_settings_save(data)


@pytest.mark.parametrize(
    "entered, used",
    [(" Garage ", "Garage"), ("", "Workshop"), ("  ", "Workshop"), (None, "Workshop")],
)
def test_a_saved_name_is_trimmed_and_never_empty(plugin, entered, used):
    save(plugin, instanceName=entered)

    assert plugin._settings.get(["instanceName"]) == used
    assert plugin._databaseManager.getInstanceName() == used


def test_other_settings_keep_the_name(plugin):
    save(plugin, instanceName="Garage")
    save(plugin, currencySymbol="$")

    assert plugin._databaseManager.getInstanceName() == "Garage"
