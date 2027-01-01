"""Tests for asking Klipper through the Moonraker connector."""

from concurrent.futures import Future
from unittest import mock

import pytest

from octoprint_PrintJobHistoryExtended.common.KlipperStatus import (
    queryKlipper,
    toolIdOfExtruder,
)

OBJECTS = {"toolhead": ["extruder"]}


def createConnection(result=None, error=None, connector="moonraker"):
    answer = Future()
    if error != None:
        answer.set_exception(error)
    else:
        answer.set_result(result)
    connection = mock.Mock()
    connection.connector = connector
    connection._client.call_method.return_value = answer
    return connection


def test_theStatusOfTheObjects():
    status = {"toolhead": {"extruder": "extruder2"}}
    connection = createConnection({"eventtime": 1.0, "status": status})

    assert queryKlipper(connection, OBJECTS) == status
    connection._client.call_method.assert_called_once_with(
        "printer.objects.query", params={"objects": OBJECTS}
    )


@pytest.mark.parametrize("connector", ["serial", "bambu", None])
def test_otherConnectorsAreNotAsked(connector):
    connection = createConnection({"status": {}}, connector=connector)

    assert queryKlipper(connection, OBJECTS) == {}
    connection._client.call_method.assert_not_called()


@pytest.mark.parametrize("connection", [None, object()])
def test_withoutAConnectionThereIsNoStatus(connection):
    assert queryKlipper(connection, OBJECTS) == {}


@pytest.mark.parametrize("result", [None, {}, {"status": None}, "error"])
def test_anAnswerWithoutAStatus(result):
    assert queryKlipper(createConnection(result), OBJECTS) == {}


def test_aFailedQueryIsNoError():
    assert queryKlipper(createConnection(error=RuntimeError("boom")), OBJECTS) == {}


def test_noAnswerInTime():
    connection = createConnection()
    connection._client.call_method.return_value = Future()

    assert queryKlipper(connection, OBJECTS, timeout=0.01) == {}


@pytest.mark.parametrize(
    "extruder, toolId",
    [
        ("extruder", "tool0"),
        ("extruder1", "tool1"),
        ("extruder12", "tool12"),
        ("extruder_stepper belted", None),
        ("", None),
        (None, None),
    ],
)
def test_theToolOfAnExtruder(extruder, toolId):
    assert toolIdOfExtruder(extruder) == toolId
