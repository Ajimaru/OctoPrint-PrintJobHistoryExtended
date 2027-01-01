"""Tell which requests to OctoPrint's API start a print."""

# As OctoPrint reads a boolean request field.
TRUE_VALUES = ("true", "yes", "y", "1")


def _isTrue(value):
    return str(value).strip().lower() in TRUE_VALUES


def isPrintStart(request):
    """Return whether a request starts the loaded file, or loads one and starts it."""
    if request.method != "POST":
        return False
    if request.endpoint == "api.uploadGcodeFile":
        return _isTrue(request.values.get("print"))
    if request.endpoint not in ("api.controlJob", "api.gcodeFileCommand"):
        return False
    data = request.get_json(silent=True)
    if isinstance(data, dict) == False:
        return False
    if request.endpoint == "api.controlJob":
        return data.get("command") in ("start", "restart")
    return data.get("command") in ("select", "slice") and _isTrue(data.get("print"))
