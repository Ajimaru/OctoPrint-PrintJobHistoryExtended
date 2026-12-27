"""Turn caught exceptions into messages that are safe to show in the browser.

The text of a database error names the host, the user and internals of the driver. It
belongs in the log, the browser only gets one of the sentences below. It translates them,
so each has to be marked with ``N_()``.
"""

import socket
import ssl

from octoprint_PrintJobHistoryExtended.common.StringUtils import N_

# By the error code of the server or of PyMySQL.
_REASONS = {
    1040: N_("The database server has too many connections."),
    # Also the answer for an unknown database, if the user may not know about it.
    1044: N_("The user may not use this database, or it does not exist on the server."),
    1045: N_("Access denied. Check the user name and password."),
    1049: N_("The database does not exist on the server. Create it first."),
    1130: N_("The database server does not accept connections from this computer."),
    # MariaDB, for a user who does not log in with a password.
    1698: N_("Access denied. Check the user name and password."),
    2003: N_("Could not reach the database server. Check host and port."),
}


def classifyConnectionError(exception, fallback):
    """Tell why a database connection failed.

    Args:
        exception: What peewee raised. The caller logs it.
        fallback: Sentence for every other reason.

    Returns:
        A fixed sentence without details of the server.
    """
    # PyMySQL keeps the error of the operating system, which it reports as 2003.
    original = getattr(exception, "orig", None)
    cause = getattr(original, "original_exception", None)
    if isinstance(cause, socket.gaierror):
        return N_("The database host is unknown. Check the host name.")
    if isinstance(cause, ssl.SSLError):
        return N_("The secure connection to the database server failed.")
    if "database must be initialized" in str(exception):
        # peewee does not even try to connect.
        return N_("The name of the database is missing.")
    if "timed out" in str(exception):
        return N_("The database server did not answer in time.")
    code = exception.args[0] if exception.args else None
    return _REASONS.get(code, fallback)
