"""Ask Klipper for what the Moonraker connector does not pass on to OctoPrint."""

import logging
import re

MOONRAKER_CONNECTOR = "moonraker"
QUERY_TIMEOUT_IN_SECONDS = 5
# Klipper's tool heads are "extruder", "extruder1", "extruder2", ...
EXTRUDER_PATTERN = re.compile(r"^extruder(\d*)$")

_logger = logging.getLogger(__name__)


# Through the connection the connector has open already. Only a query: a subscription
# would replace the connector's own.
def queryKlipper(connection, objects, timeout=QUERY_TIMEOUT_IN_SECONDS):
    """Return the status of Klipper's objects ({name: [fields]}), {} without an answer."""
    if getattr(connection, "connector", None) != MOONRAKER_CONNECTOR:
        return {}
    try:
        answer = connection._client.call_method(
            "printer.objects.query", params={"objects": objects}
        ).result(timeout=timeout)
        return answer["status"] or {}
    except Exception as e:
        _logger.debug("Klipper did not tell its status: " + str(e))
        return {}


def toolIdOfExtruder(extruder):
    """Return OctoPrint's id of a Klipper tool head, "tool1" for "extruder1", or None."""
    match = EXTRUDER_PATTERN.match(extruder or "")
    return "tool" + (match.group(1) or "0") if match else None
