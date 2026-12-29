"""Energy of a print, read from the database of the Tasmota plugin."""

import datetime
import os
import sqlite3
from contextlib import closing

import pytest

START = datetime.datetime(2026, 12, 1, 10, 0)
END = datetime.datetime(2026, 12, 1, 12, 0)
PLUGS = [
    {"ip": "192.0.2.10", "idx": "1", "label": "Printer"},
    {"ip": "192.0.2.20", "idx": "2", "label": "Strip, left"},
    {"ip": "192.0.2.20", "idx": "3", "label": "Strip, right"},
]
# Consumption of each plug during the print, in kWh.
CONSUMPTION = {("192.0.2.10", "1"): 0.5, ("192.0.2.20", "2"): 0.2}
CONSUMPTION["192.0.2.20", "3"] = 0.3


@pytest.fixture
def tasmota(plugin):
    plugin._tasmotaPluginImplementation = object()
    plugin._tasmotaPluginImplementationState = "enabled"
    plugin._settings.global_values["plugins"] = {"tasmota": {"arrSmartplugs": PLUGS}}
    folder = os.path.join(plugin.get_plugin_data_folder(), "..", "tasmota")
    os.makedirs(folder)
    with closing(sqlite3.connect(os.path.join(folder, "energy_data.db"))) as db, db:
        db.execute("CREATE TABLE energy_data(ip TEXT, idx TEXT, timestamp, total REAL)")
        for (ip, idx), consumed in CONSUMPTION.items():
            for minute, total in ((5, 10.0), (55, 10.0 + consumed)):
                timestamp = START + datetime.timedelta(minutes=minute)
                db.execute(
                    "INSERT INTO energy_data VALUES (?, ?, ?, ?)",
                    (ip, idx, timestamp.strftime("%Y-%m-%d %H:%M:%S.%f"), total),
                )
    return plugin


def measure(plugin, ip, idx):
    plugin._settings.set(["tasmotaPlugIp"], ip)
    plugin._settings.set(["tasmotaPlugIdx"], idx)
    return plugin._readMeasuredEnergyKwh(START, END)


@pytest.mark.parametrize("plug", CONSUMPTION)
def test_theSelectedChannelIsMeasured(tasmota, plug):
    assert measure(tasmota, *plug) == pytest.approx(CONSUMPTION[plug])


@pytest.mark.parametrize("idx", ["", None])
def test_withoutAChannelTheFirstOneOfThePlugIsMeasured(tasmota, idx):
    """Picking a plug used to store its address only."""
    assert measure(tasmota, "192.0.2.10", idx) == pytest.approx(0.5)
    assert measure(tasmota, "192.0.2.20", idx) == pytest.approx(0.2)


def test_withoutAChannelAnUnknownPlugIsTakenForASingleRelay(tasmota):
    tasmota._settings.global_values["plugins"]["tasmota"]["arrSmartplugs"] = []

    assert measure(tasmota, "192.0.2.10", "") == pytest.approx(0.5)


def test_nothingIsMeasuredWithoutAPlug(tasmota):
    assert measure(tasmota, "", "1") is None


def test_everyPlugHasItsOwnKey(tasmota):
    """The plugs of a power strip share their address."""
    keys = [plug["key"] for plug in tasmota._readTasmotaPlugs()]

    assert keys == ["192.0.2.10:1", "192.0.2.20:2", "192.0.2.20:3"]
