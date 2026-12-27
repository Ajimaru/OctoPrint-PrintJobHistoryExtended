"""The reason of a failed database connection, as it is shown in the browser."""

import os
import socket
import ssl

import peewee
import pytest
from babel.messages.pofile import read_po
from pymysql import err

from octoprint_PrintJobHistoryExtended.common.ErrorMessages import (
    classifyConnectionError,
)

PACKAGE_FOLDER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FALLBACK = "See octoprint.log for details."
UNREACHABLE = "Could not reach the database server. Check host and port."
NO_ANSWER = "The database server did not answer in time."
ACCESS_DENIED = "Access denied. Check the user name and password."


def error(code, text, cause=None):
    """An error as peewee hands on the one of PyMySQL."""
    original = err.OperationalError(code, text)
    if cause is not None:
        original.original_exception = cause
        text = f"{text} ({cause})"
    return peewee.OperationalError(original, code, text)


@pytest.mark.parametrize(
    "exception, reason",
    [
        (
            error(1045, "Access denied for user 'pi'@'db.local' (using password: YES)"),
            ACCESS_DENIED,
        ),
        (error(1698, "Access denied for user 'pi'@'db.local'"), ACCESS_DENIED),
        (
            error(1044, "Access denied for user 'pi'@'db.local' to database 'jobs'"),
            "The user may not use this database, or it does not exist on the server.",
        ),
        (
            error(1049, "Unknown database 'jobs'"),
            "The database does not exist on the server. Create it first.",
        ),
        (
            error(1130, "Host 'db.local' is not allowed to connect"),
            "The database server does not accept connections from this computer.",
        ),
        (
            error(1040, "Too many connections"),
            "The database server has too many connections.",
        ),
        (
            error(2003, "Can't connect to 'db.local'", socket.gaierror(-2, "unknown")),
            "The database host is unknown. Check the host name.",
        ),
        (
            error(2003, "Can't connect to 'db.local'", ssl.SSLError(1, "handshake")),
            "The secure connection to the database server failed.",
        ),
        (
            error(2003, "Can't connect to 'db.local'", ConnectionRefusedError(111, "no")),
            UNREACHABLE,
        ),
        (
            error(2003, "Can't connect to 'db.local'", socket.timeout("timed out")),
            NO_ANSWER,
        ),
        (
            error(2013, "Lost connection to MySQL server during query (timed out)"),
            NO_ANSWER,
        ),
        (error(2013, "Lost connection to MySQL server during query"), FALLBACK),
        (error(1205, "Lock wait timeout exceeded for 'pi'"), FALLBACK),
        (ValueError("Unsupported external database type: 'pi'"), FALLBACK),
        (ValueError(), FALLBACK),
    ],
)
def test_the_reason_is_a_sentence_without_details(exception, reason):
    assert classifyConnectionError(exception, FALLBACK) == reason


@pytest.mark.parametrize(
    "reason",
    [
        "The database server has too many connections.",
        "The user may not use this database, or it does not exist on the server.",
        ACCESS_DENIED,
        "The database does not exist on the server. Create it first.",
        "The database server does not accept connections from this computer.",
        UNREACHABLE,
        "The database host is unknown. Check the host name.",
        "The secure connection to the database server failed.",
        "The name of the database is missing.",
        NO_ANSWER,
        "Could not connect to the database. See octoprint.log for details.",
        "Could not read external database meta data.",
        "Could not read the local database.",
    ],
)
def test_the_browser_can_translate_every_reason(reason):
    catalog = os.path.join(PACKAGE_FOLDER, "translations/de/LC_MESSAGES/messages.po")
    with open(catalog, "rb") as file:
        message = read_po(file).get(reason)

    assert message is not None and message.string and not message.fuzzy
