"""Read the SQL dumps the plugin exports from an external database.

Nothing of a dump is ever executed. The INSERT lines are taken apart into plain values,
the statements that make the tables are recognized and skipped, and anything else
refuses the whole file.
"""

import re

from octoprint_PrintJobHistoryExtended.common.ImportRefusedError import (
    ImportRefusedError,
)

MARKER = "-- PrintJobHistoryExtended MySQL dump"
SCHEME_VERSION = "-- schemeVersion: "
# The tables refer to the jobs, whose table could not be replaced otherwise.
OPENING = [
    "SET NAMES utf8mb4;",
    "SET @pjh_saved_checks = @@SESSION.foreign_key_checks;",
    "SET SESSION foreign_key_checks = 0;",
]
CLOSING = "SET SESSION foreign_key_checks = @pjh_saved_checks;"

INCOMPLETE = "The dump file is incomplete. Export it again."

INSERT = re.compile(
    r"INSERT INTO `(\w+)` \(((?:`\w+`, )*`\w+`)\) VALUES \((.*)\);", re.ASCII | re.DOTALL
)
# A quoted text with its escapes, or a run of characters that needs no quotes.
VALUE = re.compile(
    r"'(?P<text>[^'\\]*(?:(?:\\.|'')[^'\\]*)*)'|(?P<bare>[^\s',()]+)", re.DOTALL
)
WHOLE_NUMBER = re.compile(r"-?\d+", re.ASCII)
NUMBER = re.compile(r"-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", re.ASCII)
ESCAPED = re.compile(r"\\(.)|''", re.DOTALL)
ESCAPES = {"0": "\0", "n": "\n", "r": "\r", "t": "\t", "b": "\b", "Z": "\x1a"}


def readDump(text, models, schemeVersion):
    """Read the rows of a dump.

    Args:
        text: Content of the dump file.
        models: The database models whose tables a dump has.
        schemeVersion: The database scheme version the dump must have.

    Returns:
        For each model the list of its rows, as dicts by field name.

    Raises:
        ImportRefusedError: The file is no complete dump of this plugin and scheme
            version.
    """
    # Not splitlines(): the export escapes line breaks in a text, but no other
    # characters that count as one, such as U+2028.
    lines = [line.rstrip("\r") for line in text.split("\n")]
    _checkHeader(lines, schemeVersion)

    modelsByTable = {model._meta.table_name: model for model in models}
    rows = {model: [] for model in models}
    createdTables = set()
    statement = None
    for lineNumber, statement in _statements(lines):
        if statement in OPENING or statement == CLOSING:
            continue
        ignored = re.match(
            r"DROP TABLE IF EXISTS `(\w+)`;$|CREATE TABLE `(\w+)` \(", statement, re.ASCII
        )
        if ignored and (ignored.group(1) or ignored.group(2)) in modelsByTable:
            createdTables.add(ignored.group(2))
            continue
        row = _readInsert(statement, modelsByTable)
        if row is None:
            if not any(lines[lineNumber + statement.count("\n") :]):
                raise ImportRefusedError(INCOMPLETE)
            raise ImportRefusedError(
                "Line "
                + str(lineNumber)
                + " of the dump is none the plugin writes. Export it again."
            )
        rows[row[0]].append(row[1])

    # Older versions did not switch off the checks, nor on again at the end.
    isWrapped = OPENING[-1] in lines
    if not modelsByTable.keys() <= createdTables or (isWrapped and statement != CLOSING):
        raise ImportRefusedError(INCOMPLETE)
    return rows


def _checkHeader(lines, schemeVersion):
    if lines[0] != MARKER:
        raise ImportRefusedError("The file is no SQL dump of PrintJobHistoryExtended.")
    dumpVersion = None
    for line in lines:
        if not line.startswith("--"):
            break
        if re.fullmatch(re.escape(SCHEME_VERSION) + r"\d+", line, re.ASCII):
            dumpVersion = int(line[len(SCHEME_VERSION) :])
    if dumpVersion is None:
        raise ImportRefusedError("The dump does not tell its database scheme version.")
    if dumpVersion != schemeVersion:
        raise ImportRefusedError(
            "The dump has database scheme version "
            + str(dumpVersion)
            + ", but this plugin needs version "
            + str(schemeVersion)
            + ". Export and import with the same version of the plugin."
        )


def _statements(lines):
    # Each statement with the number of its first line. A text never holds a line break,
    # so a line that ends with a semicolon ends its statement.
    statement = []
    for lineNumber, line in enumerate(lines, 1):
        if not statement and (not line or line.startswith("--")):
            continue
        statement.append(line)
        if line.endswith(";"):
            yield lineNumber - len(statement) + 1, "\n".join(statement)
            statement = []
    if statement:
        raise ImportRefusedError(INCOMPLETE)


def _readInsert(statement, modelsByTable):
    # (model, row) of an INSERT, None if the plugin did not write it.
    insert = INSERT.fullmatch(statement)
    if insert is None or insert.group(1) not in modelsByTable:
        return None
    model = modelsByTable[insert.group(1)]
    columnNames = insert.group(2).strip("`").split("`, `")
    values = _readValues(insert.group(3))
    if (
        values is None
        or len(values) != len(columnNames)
        or len(set(columnNames)) != len(columnNames)
        or "databaseId" not in columnNames
        or not set(columnNames) <= set(model._meta.columns)
    ):
        return None
    fields = [model._meta.columns[columnName] for columnName in columnNames]
    return model, {
        field.name: field.python_value(value) for field, value in zip(fields, values)
    }


def _readValues(text):
    # The values between the brackets of an INSERT, None if there is anything but texts,
    # numbers and NULL.
    values = []
    position = 0
    while True:
        value = VALUE.match(text, position)
        if value is None:
            return None
        bare = value.group("bare")
        if bare is None:
            values.append(ESCAPED.sub(_unescape, value.group("text")))
        elif bare == "NULL":
            values.append(None)
        elif WHOLE_NUMBER.fullmatch(bare):
            values.append(int(bare))
        elif NUMBER.fullmatch(bare):
            values.append(float(bare))
        else:
            return None
        position = value.end()
        if position == len(text):
            return values
        if not text.startswith(", ", position):
            return None
        position += 2


def _unescape(match):
    character = match.group(1)
    return "'" if character is None else ESCAPES.get(character, character)
