"""The instance name, which tells the print jobs of several OctoPrints apart."""

# pylint: disable=protected-access

import pytest


@pytest.mark.parametrize(
    "entered, used",
    [(" Garage ", "Garage"), ("", "Workshop"), ("  ", "Workshop"), (None, "Workshop")],
)
def test_a_saved_name_is_trimmed_and_never_empty(plugin, save_settings, entered, used):
    save_settings(instanceName=entered)

    assert plugin._settings.get(["instanceName"]) == used
    assert plugin._databaseManager.getInstanceName() == used


def test_other_settings_keep_the_name(plugin, save_settings):
    save_settings(instanceName="Garage")
    save_settings(currencySymbol="$")

    assert plugin._databaseManager.getInstanceName() == "Garage"
