"""Convert print job models to JSON-ready dicts for the UI and exports."""

from octoprint_PrintJobHistoryExtended.CameraManager import CameraManager
from octoprint_PrintJobHistoryExtended.common import StringUtils
from octoprint_PrintJobHistoryExtended.common.NoteSanitizer import sanitizeNoteHtml


# fileManager is no longer read here, but stays in the signature: eleven call sites pass
# it, and churning them all is not worth it inside a bug fix.
def transformPrintJobModel(job, fileManager, deleteDateTimeFromDict=True):
    """Return a print job model as JSON-ready dict, notes cleaned.

    Args:
        job: Print job model.
        fileManager: OctoPrint's file manager, to check the file.
        deleteDateTimeFromDict: Drop the datetime fields.
    """
    jobAsDict = job.__data__
    # Notes stored before cleaning existed (or imported from other databases) are cleaned
    # here.
    if "noteHtml" in jobAsDict:
        jobAsDict["noteHtml"] = sanitizeNoteHtml(jobAsDict["noteHtml"])

    jobAsDict["printStartDateTimeFormatted"] = job.printStartDateTime.strftime(
        "%d.%m.%Y %H:%M"
    )
    if job.printEndDateTime:
        jobAsDict["printEndDateTimeFormatted"] = job.printEndDateTime.strftime(
            "%d.%m.%Y %H:%M"
        )
    # # Calculate duration
    # duration = job.printEndDateTime - job.printStartDateTime
    duration = job.duration
    durationFormatted = StringUtils.secondsToText(duration)
    jobAsDict["durationFormatted"] = durationFormatted

    fileSize = job.fileSize
    fileSizeFormatted = StringUtils.get_formatted_size(fileSize)
    jobAsDict["fileSizeFormatted"] = fileSizeFormatted
    # -- filament
    allFilaments = job.getFilamentModels()
    if allFilaments != None:
        allFilamentDict = {}
        for filament in allFilaments:
            filamentDict = filament.__data__
            filamentDict["usedWeight"] = StringUtils.formatFloatSave(
                "{:.02f}", filamentDict["usedWeight"], ""
            )

            filamentDict["usedLengthFormatted"] = StringUtils.formatFloatSave(
                "{:.02f}", convertMM2M(filamentDict["usedLength"]), ""
            )
            filamentDict["calculatedLengthFormatted"] = StringUtils.formatFloatSave(
                "{:.02f}", convertMM2M(filamentDict["calculatedLength"]), ""
            )

            filamentDict["usedCost"] = StringUtils.formatFloatSave(
                "{:.02f}", filamentDict["usedCost"], ""
            )
            # remove datetime, because not json serializable
            if deleteDateTimeFromDict:
                del filamentDict["created"]
            # put to overall model
            allFilamentDict[filamentDict["toolId"]] = filamentDict

        jobAsDict["filamentModels"] = allFilamentDict
    # -- temperatures
    allTemperatures = job.getTemperatureModels()
    if not allTemperatures == None and len(allTemperatures) > 0:
        allTempsAsList = list()

        for temp in allTemperatures:
            tempAsDict = dict()
            tempAsDict["sensorName"] = temp.sensorName
            # A text, as the report templates of the users expect it.
            tempAsDict["sensorValue"] = StringUtils.temperatureToText(temp.sensorValue)
            allTempsAsList.append(tempAsDict)

        jobAsDict["temperatureModels"] = allTempsAsList
    # -- costs
    isCostsAvailable = False
    costs = job.getCosts()
    if costs != None:
        costsAsDict = costs.__data__
        del costsAsDict["created"]
        jobAsDict["costs"] = costsAsDict
        isCostsAvailable = True
    jobAsDict["isCostsAvailable"] = isCostsAvailable
    # -- images
    jobAsDict["snapshotFilename"] = CameraManager.buildSnapshotFilename(
        job.printStartDateTime
    )
    # remove timedelta object, because could not transferred to client
    if deleteDateTimeFromDict:
        del jobAsDict["printStartDateTime"]
        del jobAsDict["printEndDateTime"]
        del jobAsDict["created"]

    # Whether the file can still be selected for printing is deliberately NOT answered
    # here: it touches the disk, and this runs for every row of the table. The edit dialog
    # asks for the one job it shows (see the printJobReprintable route).

    return jobAsDict


def transformAllPrintJobModels(allJobsModels, fileManager, deleteDateTimeFromDict=True):
    """Return a list of print job models as JSON-ready dicts."""

    result = []
    for job in allJobsModels:
        jobAsDict = transformPrintJobModel(job, fileManager, deleteDateTimeFromDict)
        result.append(jobAsDict)

    return result


#  convert mm to m
def convertMM2M(value):
    """Convert millimetres to metres; an empty string for no float value."""
    if value == None or not isinstance(value, float):
        return ""
    floatValue = float(value)
    return floatValue / 1000.0
