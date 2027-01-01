"""
Tests for the user of a print job.

Snapmaker U1, 2027-01-01: a print started in the browser by "pi" was stored without a
user. The Moonraker connector drops the user OctoPrint starts the print with, so
PrintStarted names none, and OctoPrint takes the one who loaded the file off the job.
"""

import logging
from unittest import mock

import flask
import pytest

from octoprint_PrintJobHistoryExtended import PrintJobHistoryExtendedPlugin

PLUGIN = "octoprint_PrintJobHistoryExtended"
START = {"origin": "printer", "path": "a.gcode", "name": "a.gcode", "size": 1}
JOB = "/api/job"
FILE = "/api/files/printer/a.gcode"
UPLOAD = "/api/files/local"


@pytest.fixture
def clock():
    with mock.patch(PLUGIN + ".time.monotonic", return_value=1000.0) as monotonic:
        yield monotonic


@pytest.fixture
def plugin(clock):
    plugin = PrintJobHistoryExtendedPlugin.__new__(PrintJobHistoryExtendedPlugin)
    plugin._logger = logging.getLogger("test")
    plugin._startRequest = None
    plugin._readAndAssignCurrentTemperatureDelayed = mock.Mock()
    return plugin


def request(plugin, path, user="pi", method="POST", **body):
    app = flask.Flask(__name__)
    for rule, endpoint in (
        ("/api/job", "api.controlJob"),
        ("/api/files/<target>", "api.uploadGcodeFile"),
        ("/api/files/<target>/<path:path>", "api.gcodeFileCommand"),
        ("/api/connection", "api.connectionCommand"),
    ):
        app.add_url_rule(rule, endpoint, lambda **kwargs: "", methods=["GET", "POST"])
    currentUser = mock.Mock()
    currentUser.get_name.return_value = user
    [handler] = plugin.before_request_hook(plugin=plugin)
    context = app.test_request_context(path, method=method, **body)
    with context, mock.patch(PLUGIN + ".current_user", new=currentUser):
        # anything but None would answer the request
        assert handler() is None


def userOfThePrint(plugin, **payload):
    plugin._createPrintJobModel(dict(START, **payload))
    return plugin._currentPrintJobModel.userName


@pytest.mark.parametrize(
    "path, body",
    [
        (JOB, {"json": {"command": "start"}}),
        (JOB, {"json": {"command": "restart"}}),
        (FILE, {"json": {"command": "select", "print": True}}),
        (FILE, {"json": {"command": "slice", "print": "true"}}),
        (UPLOAD, {"data": {"print": "true"}}),
    ],
)
def test_theOneWhoRequestedTheStart(plugin, path, body):
    request(plugin, path, **body)
    assert userOfThePrint(plugin) == "pi"


@pytest.mark.parametrize(
    "path, body",
    [
        (JOB, {"json": {"command": "cancel"}}),
        (JOB, {"json": {"command": "start"}, "method": "GET"}),
        (JOB, {"data": "no json"}),
        (JOB, {"json": ["start"]}),
        (FILE, {"json": {"command": "select"}}),
        (FILE, {"json": {"command": "select", "print": False}}),
        (FILE, {"json": {"command": "move", "print": True}}),
        (UPLOAD, {"data": {"select": "true"}}),
        (UPLOAD, {"data": {"print": "false"}}),
        ("/api/connection", {"json": {"command": "start"}}),
    ],
)
def test_otherRequestsStartNoPrint(plugin, path, body):
    request(plugin, path, **body)
    assert userOfThePrint(plugin) is None


def test_whatOctoPrintReportsCounts(plugin):
    request(plugin, JOB, json={"command": "start"})
    assert userOfThePrint(plugin, owner="admin") == "admin"

    request(plugin, JOB, json={"command": "start"})
    assert userOfThePrint(plugin, user="admin") == "admin"


def test_aRequestStartsOnePrint(plugin):
    request(plugin, JOB, json={"command": "start"})
    assert userOfThePrint(plugin, owner="admin") == "admin"
    # the next one is started at the printer
    assert userOfThePrint(plugin) is None


def test_aStartThatCameToNothing(plugin, clock):
    request(plugin, JOB, json={"command": "start"})
    clock.return_value += 601
    assert userOfThePrint(plugin) is None


def test_theLastRequestCounts(plugin):
    request(plugin, JOB, json={"command": "start"})
    request(plugin, JOB, user="admin", json={"command": "start"})
    assert userOfThePrint(plugin) == "admin"


def test_aGuestHasNoName(plugin):
    request(plugin, JOB, user=None, json={"command": "start"})
    assert userOfThePrint(plugin) is None


def test_aRequestThatCannotBeReadIsLetThrough(plugin):
    with mock.patch(PLUGIN + ".isPrintStart", side_effect=RuntimeError("boom")):
        request(plugin, JOB, json={"command": "start"})
    assert userOfThePrint(plugin) is None
