"""Read slicer settings from files stored on the printer, including 3MF archives."""

import ftplib
import os
import re
import shutil
import tempfile
import zipfile

from .PrintJobUtils import isSameFilePath
from .SlicerSettingsParser import SlicerSettingsParser

PLATE_GCODE_PATTERN = re.compile(r"^Metadata/plate_(\d+)\.gcode$", re.IGNORECASE)


# Maps the job path a connector reports onto a file that exists on printer storage.
# Some connectors append ".gcode.3mf" to a job that was sent as plain ".gcode".
def resolvePrinterFilePath(fileExists, path):
    """Return the existing path of a printer file, trying 3MF suffixes too, or None."""
    if fileExists(path):
        return path
    for suffix in (".gcode.3mf", ".3mf"):
        if path.endswith(suffix):
            candidate = path[: -len(suffix)]
            if suffix == ".gcode.3mf":
                candidate += ".gcode"
            if fileExists(candidate):
                return candidate
    return path


# A download may fail for many reasons, this one is final
def isRefusedByPrinter(error):
    """Return whether a download failed because the printer has no such file."""
    while error != None:
        if isinstance(error, ftplib.error_perm) and str(error).startswith("550"):
            return True
        error = error.__cause__
    return False


# The file of a job that is named without its folder
def findNewestFileNamed(printerFiles, name):
    """Return the newest printer file of that name in any folder, or None."""
    matches = [f for f in printerFiles if isSameFilePath(name, f.path)]
    dated = [f for f in matches if f.date != None]
    if len(dated) > 0:
        return max(dated, key=lambda f: f.date)
    return matches[0] if len(matches) > 0 else None


# The G-code member of a sliced 3MF for the given plate, or the only one there is
def selectPlateGcode(memberNames, plate):
    """Return the archive member with the G-code of a plate, or the only one, or None."""
    plateMembers = {}
    for name in memberNames:
        matched = PLATE_GCODE_PATTERN.match(name)
        if matched:
            plateMembers[int(matched.group(1))] = name
    try:
        plate = int(plate)
    except (TypeError, ValueError):
        plate = 1
    if plate in plateMembers:
        return plateMembers[plate]
    if len(plateMembers) == 1:
        return next(iter(plateMembers.values()))
    return None


def _copyToTempFile(sourceStream):
    tempFile = tempfile.NamedTemporaryFile(delete=False, suffix=".pjh")
    try:
        shutil.copyfileobj(sourceStream, tempFile)
    finally:
        tempFile.close()
    return tempFile.name


# Reads the slicer settings from a printer-hosted file (plain G-code or sliced 3MF).
# The stream may not support seek(), so it is copied to a temporary file first.
# Returns the settings as text, or None when the file has none.
def readSlicerSettingsFromStream(stream, plate, slicerSettingsExpressions, logger):
    """Return the slicer settings text of a G-code or 3MF stream, or None."""
    tempPaths = []
    try:
        try:
            tempPaths.append(_copyToTempFile(stream))
        finally:
            if hasattr(stream, "close"):
                stream.close()

        gcodePath = tempPaths[0]
        if zipfile.is_zipfile(gcodePath):
            with zipfile.ZipFile(gcodePath) as zipFile:
                memberName = selectPlateGcode(zipFile.namelist(), plate)
                if memberName == None:
                    logger.info("The 3MF contains no sliced G-code, no slicer settings")
                    return None
                with zipFile.open(memberName) as member:
                    gcodePath = _copyToTempFile(member)
                    tempPaths.append(gcodePath)

        slicerSettings = SlicerSettingsParser(logger).extractSlicerSettings(
            gcodePath, slicerSettingsExpressions
        )
        if (
            slicerSettings.settingsAsText == None
            or len(slicerSettings.settingsAsText) == 0
        ):
            return None
        return slicerSettings.settingsAsText
    finally:
        for tempPath in tempPaths:
            try:
                os.remove(tempPath)
            except OSError:
                pass
