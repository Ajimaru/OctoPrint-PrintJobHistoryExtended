"""A print job keeps its file when that is moved or renamed in OctoPrint."""

# pylint: disable=protected-access,redefined-outer-name

import os
from unittest import mock

import pytest
from conftest import use_database

from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel

OWN = "Workshop"
OTHER = "Garage"


def file_moved(source, destination, sourceStorage="local", destinationStorage="local"):
    """The payload OctoPrint 2.0 sends with FileMoved."""
    return {
        "source_storage": sourceStorage,
        "source_path": source,
        "source_name": source.split("/")[-1],
        "source_type": ["machinecode", "gcode"],
        "destination_storage": destinationStorage,
        "destination_path": destination,
        "destination_name": destination.split("/")[-1],
        "destination_type": ["machinecode", "gcode"],
        "storage": sourceStorage,
    }


def folder_moved(source, destination):
    """The payload OctoPrint 2.0 sends with FolderMoved."""
    return {
        "storage": "local",
        "source_path": source,
        "source_name": source.split("/")[-1],
        "destination_path": destination,
        "destination_name": destination.split("/")[-1],
    }


@pytest.fixture
def store(plugin, store_job):
    """Store a print job of the file at a path; returns its id."""

    def store_path(path, instanceName=OWN, fileOrigin="local"):
        databaseId = store_job(fileName=path.split("/")[-1])
        PrintJobModel.update(
            filePathName=path, instanceName=instanceName, fileOrigin=fileOrigin
        ).where(PrintJobModel.databaseId == databaseId).execute()
        # As at the end of a request, an event may come on any thread.
        plugin._databaseManager.releaseThreadConnection()
        return databaseId

    return store_path


@pytest.fixture
def popup(plugin):
    """The callback that shows errors in the browser."""
    with mock.patch.object(plugin._databaseManager, "sendErrorMessageToClient") as send:
        yield send


def path_of(plugin, databaseId):
    return plugin._databaseManager.loadPrintJob(databaseId).filePathName


def test_a_moved_file_is_followed(plugin, store, popup):
    moved = store("Benchy.gcode")
    again = store("Benchy.gcode")
    other = store("Rocket.gcode")

    plugin.on_event("FileMoved", file_moved("Benchy.gcode", "done/Benchy.gcode"))

    assert path_of(plugin, moved) == path_of(plugin, again) == "done/Benchy.gcode"
    assert path_of(plugin, other) == "Rocket.gcode"
    popup.assert_not_called()


def test_a_renamed_file_leaves_the_name_in_the_history(plugin, store):
    # The name can be edited in the dialog, and it is the one that was printed.
    databaseId = store("Benchy.gcode")

    plugin.on_event("FileMoved", file_moved("Benchy.gcode", "Boat.gcode"))

    printJob = plugin._databaseManager.loadPrintJob(databaseId)
    assert printJob.filePathName == "Boat.gcode"
    assert printJob.fileName == "Benchy.gcode"


def test_a_moved_file_can_be_printed_again(plugin, store, tmp_path):
    uploads = tmp_path / "uploads"
    (uploads / "done").mkdir(parents=True)
    plugin._file_manager.path_in_storage.side_effect = lambda storage, path: path
    plugin._file_manager.path_on_disk.side_effect = lambda storage, path: str(
        uploads / path
    )
    databaseId = store("Benchy.gcode")
    (uploads / "Benchy.gcode").write_text("G28")
    os.rename(uploads / "Benchy.gcode", uploads / "done" / "Benchy.gcode")

    def is_printable():
        printJob = plugin._databaseManager.loadPrintJob(databaseId)
        return plugin._resolvePrintJobFile(printJob)["isRePrintable"]

    assert not is_printable()
    plugin.on_event("FileMoved", file_moved("Benchy.gcode", "done/Benchy.gcode"))
    assert is_printable()


def test_a_moved_folder_is_followed(plugin, store):
    inside = store("old/Benchy.gcode")
    below = store("old/sub/Rocket.gcode")
    similar = store("older/Benchy.gcode")
    deeper = store("archive/old/Benchy.gcode")
    sameName = store("old")

    plugin.on_event("FolderMoved", folder_moved("old", "2026/new"))

    assert path_of(plugin, inside) == "2026/new/Benchy.gcode"
    assert path_of(plugin, below) == "2026/new/sub/Rocket.gcode"
    assert path_of(plugin, similar) == "older/Benchy.gcode"
    assert path_of(plugin, deeper) == "archive/old/Benchy.gcode"
    assert path_of(plugin, sameName) == "old"


@pytest.mark.parametrize("other", ["aXb/c.gcode", "a_bb/c.gcode", "A_B/c.gcode"])
def test_only_the_exact_folder_counts(plugin, store, other):
    # "_" and "%" are wildcards in SQL, and LIKE does not mind the case.
    databaseId = store(other)

    plugin.on_event("FolderMoved", folder_moved("a_b", "new"))
    plugin.on_event("FolderMoved", folder_moved("a%b", "new"))

    assert path_of(plugin, databaseId) == other


def test_only_the_exact_file_counts(plugin, store):
    databaseId = store("benchy.gcode")

    plugin.on_event("FileMoved", file_moved("Benchy.gcode", "done/Benchy.gcode"))

    assert path_of(plugin, databaseId) == "benchy.gcode"


def test_a_file_moved_to_the_printer_is_found_there(plugin, store):
    databaseId = store("Benchy.gcode")
    onPrinter = store("Benchy.gcode", fileOrigin="printer")

    plugin.on_event(
        "FileMoved",
        file_moved("Benchy.gcode", "sd/Benchy.gcode", destinationStorage="printer"),
    )

    printJob = plugin._databaseManager.loadPrintJob(databaseId)
    assert (printJob.fileOrigin, printJob.filePathName) == ("printer", "sd/Benchy.gcode")
    assert path_of(plugin, onPrinter) == "Benchy.gcode"


def test_a_job_without_an_origin_is_a_local_one(plugin, store):
    # A job from a CSV file has none.
    databaseId = store("Benchy.gcode", fileOrigin=None)

    plugin.on_event("FileMoved", file_moved("Benchy.gcode", "done/Benchy.gcode"))

    printJob = plugin._databaseManager.loadPrintJob(databaseId)
    assert (printJob.fileOrigin, printJob.filePathName) == (None, "done/Benchy.gcode")


@pytest.mark.parametrize("nameless", [None, ""])
def test_the_local_database_only_holds_files_of_this_instance(plugin, store, nameless):
    databaseId = store("Benchy.gcode", instanceName=nameless)

    plugin.on_event("FileMoved", file_moved("Benchy.gcode", "done/Benchy.gcode"))

    assert path_of(plugin, databaseId) == "done/Benchy.gcode"


@pytest.mark.parametrize("name", [OTHER, OWN.upper(), None, ""])
def test_the_files_of_other_instances_are_left_alone(plugin, store, external, name):
    # Every instance has files of its own, whatever they are called. A job without a name
    # may belong to any of them.
    use_database(plugin, external)
    own = store("Benchy.gcode")
    databaseId = store("Benchy.gcode", instanceName=name)

    plugin.on_event("FileMoved", file_moved("Benchy.gcode", "done/Benchy.gcode"))

    assert path_of(plugin, own) == "done/Benchy.gcode"
    assert path_of(plugin, databaseId) == "Benchy.gcode"


def test_a_conflict_with_another_instance_is_tried_again(plugin, store, popup, fail):
    databaseId = store("Benchy.gcode")

    with fail(PrintJobModel, "update") as calls:
        plugin.on_event("FileMoved", file_moved("Benchy.gcode", "done/Benchy.gcode"))

    assert len(calls) == 2
    assert path_of(plugin, databaseId) == "done/Benchy.gcode"
    popup.assert_not_called()


def test_a_server_that_is_gone_does_not_stop_the_events(
    plugin, store, external, popup, server_is_gone
):
    use_database(plugin, external)
    databaseId = store("Benchy.gcode")

    with server_is_gone(times=99):
        plugin.on_event("FileMoved", file_moved("Benchy.gcode", "done/Benchy.gcode"))

    popup.assert_called_once()
    assert "Benchy.gcode" in popup.call_args.args[1]
    assert path_of(plugin, databaseId) == "Benchy.gcode"


def test_an_incomplete_event_changes_nothing(plugin, store, popup):
    databaseId = store("Benchy.gcode")

    plugin.on_event("FileMoved", {"storage": "local"})
    plugin.on_event("FolderMoved", {"storage": "local", "source_path": ""})

    assert path_of(plugin, databaseId) == "Benchy.gcode"
    popup.assert_not_called()
