"""Blueprint API mixin: print jobs, statistics, calendar, snapshots, database,
CSV import/export, reports and the legacy migration.

Read routes need the view permission, changes the edit, delete or settings
permission.
"""

import json
import os
import shutil
import sqlite3
import tempfile
import threading
from datetime import datetime, timedelta

import flask
import octoprint.plugin
from flask import Response, request, send_file
from flask_login import current_user
from octoprint.access.permissions import Permissions
from octoprint.filemanager import FileDestinations
from octoprint.server.util.flask import no_firstrun_access

from octoprint_PrintJobHistoryExtended import (
    CostModel,
    FilamentModel,
    PrintJobModel,
    TemperatureModel,
)
from octoprint_PrintJobHistoryExtended.api import (
    TransformPrintJob2JSON,
    TransformSlicerSettings2JSON,
)
from octoprint_PrintJobHistoryExtended.CameraManager import CameraManager
from octoprint_PrintJobHistoryExtended.common import (
    CSVExportImporter,
    PrintCalendar,
    PrintJobUtils,
    StringUtils,
)
from octoprint_PrintJobHistoryExtended.common.NoteSanitizer import sanitizeNoteHtml
from octoprint_PrintJobHistoryExtended.common.SettingsKeys import SettingsKeys
from octoprint_PrintJobHistoryExtended.models.CostModel import (
    costParts,
    sumOfCostParts,
)
from octoprint_PrintJobHistoryExtended.services.SlicerSettingsService import (
    SlicerSettingsService,
)


def resolvedInside(path, folder):
    """Return path resolved to an absolute path if it lies inside folder, else None."""
    resolved = os.path.realpath(path)
    if resolved.startswith(os.path.realpath(folder) + os.sep):
        return resolved
    return None


#############################################################
# Internal API for all Frontend communications
#############################################################


class PrintJobHistoryExtendedAPI(octoprint.plugin.BlueprintPlugin):
    """Blueprint routes of the plugin, mixed into the plugin class."""

    def is_blueprint_csrf_protected(self):
        """Enable CSRF protection for the blueprint routes."""
        return True

    def get_blueprint(self):
        """Blueprint as built by OctoPrint, plus a leak detector.

        It only WARNS, it never closes: the CSV export streams its response after the view
        has returned, so closing here would cut the download off mid-file. Connections are
        released in DatabaseManager._connectionScope; this just makes a future regression
        show up as a log line instead of as HTTP 500s weeks later.
        """
        blueprint = super().get_blueprint()
        if (
            blueprint == None
            or getattr(self, "_connectionLeakCheckRegistered", False) == True
        ):
            return blueprint

        self._connectionLeakCheckRegistered = True

        @blueprint.teardown_request
        def _warnOnUnreleasedConnection(error):
            try:
                databaseManager = getattr(self, "_databaseManager", None)
                if databaseManager == None:
                    return
                depth = getattr(databaseManager._connectionDepth, "value", 0)
                if depth != 0:
                    self._logger.warning(
                        "A database connection scope was still open at the end of the "
                        "request"
                        " (depth " + str(depth) + "). This leaks a pool slot."
                    )
            except Exception:
                pass  # a diagnostic must never break the request

        return blueprint

    # The dialog only shows rounded values - lengths in metres, weights and costs with two
    # decimals, times to the minute - and sends exactly those back on save. Taken over as
    # they came in, every save degraded the job a little more, even without a change (K9
    # job 147: 562.66 mm became 560 mm, an electricity cost of 0.00175 became 0). A value
    # within the display rounding of the stored one was not changed by the user.
    def _keepStoredUnlessChanged(self, storedValue, newValue, displayStep):
        if storedValue == None or newValue == None:
            return newValue
        try:
            if abs(float(storedValue) - float(newValue)) <= displayStep / 2.0 + 1e-9:
                return storedValue
        except (TypeError, ValueError):
            pass
        return newValue

    def _keepStoredDateTimeUnlessChanged(self, storedDateTime, newDateTime):
        if storedDateTime == None or newDateTime == None:
            return newDateTime
        if storedDateTime.replace(second=0, microsecond=0) == newDateTime:
            return storedDateTime
        return newDateTime

    def _readDateTimeFromJson(self, key, jsonData, storedDateTime):
        newDateTime = StringUtils.transformToDateTimeOrNone(
            self._getValueFromJSONOrNone(key, jsonData)
        )
        return self._keepStoredDateTimeUnlessChanged(storedDateTime, newDateTime)

    def _updatePrintJobFromJson(self, printJobModel, jsonData):
        # transfer header values
        printJobModel.userName = self._getValueFromJSONOrNone("userName", jsonData)
        printJobModel.fileName = self._getValueFromJSONOrNone("fileName", jsonData)
        # printJobModel.filePathName = self._getValueFromJSONOrNone("fileName", jsonData)
        # # pech
        printJobModel.printStartDateTime = self._readDateTimeFromJson(
            "printStartDateTimeFormatted", jsonData, printJobModel.printStartDateTime
        )
        printJobModel.printEndDateTime = self._readDateTimeFromJson(
            "printEndDateTimeFormatted", jsonData, printJobModel.printEndDateTime
        )
        printJobModel.duration = self._getValueFromJSONOrNone("duration", jsonData)
        printJobModel.printedHeight = self._getValueFromJSONOrNone(
            "printedHeight", jsonData
        )
        printJobModel.printedLayers = self._getValueFromJSONOrNone(
            "printedLayers", jsonData
        )

        # changeable...
        printJobModel.printStatusResult = self._getValueFromJSONOrNone(
            "printStatusResult", jsonData
        )
        printJobModel.noteText = self._getValueFromJSONOrNone("noteText", jsonData)
        printJobModel.noteDeltaFormat = json.dumps(
            self._getValueFromJSONOrNone("noteDeltaFormat", jsonData)
        )
        # Only the editor's formatting is stored: no scripts, handlers or other tags.
        printJobModel.noteHtml = sanitizeNoteHtml(
            self._getValueFromJSONOrNone("noteHtml", jsonData)
        )
        printJobModel.printedLayers = self._getValueFromJSONOrNone(
            "printedLayers", jsonData
        )
        printJobModel.printedHeight = self._getValueFromJSONOrNone(
            "printedHeight", jsonData
        )

        filamentModelTotal = printJobModel.getFilamentModelByToolId("total")
        if filamentModelTotal == None:
            # A capture that failed half way stored the job without its "total" row, and
            # the job could then not be saved at all
            filamentModelTotal = FilamentModel()
            filamentModelTotal.toolId = "total"
            printJobModel.addFilamentModel(filamentModelTotal)

        filamentModelTotal.vendor = self._getValueFromJSONOrNone("vendor", jsonData)
        filamentModelTotal.spoolName = self._getValueFromJSONOrNone("spoolName", jsonData)
        filamentModelTotal.material = self._getValueFromJSONOrNone("material", jsonData)
        # lengths are shown in metres with two decimals, i.e. in steps of 10 mm
        filamentModelTotal.usedLength = self._keepStoredUnlessChanged(
            filamentModelTotal.usedLength,
            self._convertM2MM(
                self._getValueFromJSONOrNone("usedLengthFormatted", jsonData)
            ),
            10.0,
        )
        filamentModelTotal.calculatedLength = self._keepStoredUnlessChanged(
            filamentModelTotal.calculatedLength,
            self._convertM2MM(
                self._getValueFromJSONOrNone("calculatedLengthFormatted", jsonData)
            ),
            10.0,
        )
        filamentModelTotal.usedWeight = self._keepStoredUnlessChanged(
            filamentModelTotal.usedWeight,
            self._getValueFromJSONOrNone("usedWeight", jsonData),
            0.01,
        )
        filamentModelTotal.usedCost = self._keepStoredUnlessChanged(
            filamentModelTotal.usedCost,
            self._getValueFromJSONOrNone("usedCost", jsonData),
            0.01,
        )

        # temperatureModel = TemperatureModel
        if printJobModel.databaseId != None:
            allTemperaturesModels = printJobModel.getTemperatureModels()
        else:
            allTemperaturesModels = printJobModel.allTemperatures
        for tempModel in allTemperaturesModels:
            sensorName = StringUtils.to_native_str(tempModel.sensorName)
            # sensorValue is NOT NULL: a value the request does not carry keeps the stored
            # one, instead of failing the whole save
            if sensorName == "bed":
                newBedTemp = self._getValueFromJSONOrNone("temperatureBed", jsonData)
                if newBedTemp != None:
                    tempModel.sensorValue = newBedTemp
                continue
            if sensorName.startswith("tool"):
                newToolTemp = self._getValueFromJSONOrNone("temperatureNozzle", jsonData)
                if newToolTemp != None:
                    tempModel.sensorValue = newToolTemp

        # Costs (if present)
        totalCosts = self._toFloatFromJSONOrNone("totalCosts", jsonData)
        filamentCost = self._toFloatFromJSONOrNone("filamentCost", jsonData)
        electricityCost = self._toFloatFromJSONOrNone("electricityCost", jsonData)
        printerCost = self._toFloatFromJSONOrNone("printerCost", jsonData)
        sparePartsCost = self._toFloatFromJSONOrNone("sparePartsCost", jsonData)
        otherCostLabel = self._getValueFromJSONOrNone("otherCostLabel", jsonData)
        otherCost = self._toFloatFromJSONOrNone("otherCost", jsonData)
        withDefaultSpoolValues = self._getValueFromJSONOrNone(
            "withDefaultSpoolValues", jsonData
        )

        if (
            totalCosts != None
            or filamentCost != None
            or electricityCost != None
            or printerCost != None
            or sparePartsCost != None
            or otherCost != None
        ):
            # okay, we need to save the data, update or insert
            if printJobModel.getCosts() == None:
                costs = CostModel()
                printJobModel.setCosts(costs)
            else:
                costs = printJobModel.getCosts()

            costs.filamentCost = self._keepStoredUnlessChanged(
                costs.filamentCost, filamentCost, 0.01
            )
            costs.electricityCost = self._keepStoredUnlessChanged(
                costs.electricityCost, electricityCost, 0.01
            )
            costs.printerCost = self._keepStoredUnlessChanged(
                costs.printerCost, printerCost, 0.01
            )
            costs.sparePartsCost = self._keepStoredUnlessChanged(
                costs.sparePartsCost, sparePartsCost, 0.01
            )
            costs.otherCostLabel = otherCostLabel
            costs.otherCost = self._keepStoredUnlessChanged(
                costs.otherCost, otherCost, 0.01
            )
            costs.withDefaultSpoolValues = withDefaultSpoolValues
            # The dialog cannot edit the total, it adds up the rounded parts itself. Added
            # up here from the parts as stored, it stays exact.
            if any(part != None for part in costParts(costs)):
                costs.totalCosts = sumOfCostParts(costs)
            else:
                costs.totalCosts = self._keepStoredUnlessChanged(
                    costs.totalCosts, totalCosts, 0.01
                )

        return printJobModel

    def _getValueFromJSONOrNone(self, key, values):
        if key in values:
            return values[key]
        return None

    def _toIntFromJSONOrNone(self, key, json):
        value = self._getValueFromJSONOrNone(key, json)
        if value != None:
            if StringUtils.isNotEmpty(value):
                try:
                    value = int(value)
                except Exception as e:
                    errorMessage = str(e)
                    self._logger.error(
                        "could not transform value '"
                        + str(value)
                        + "' for key '"
                        + key
                        + "' to int:"
                        + errorMessage
                    )
                    value = None
            else:
                value = None
        return value

    def _toFloatFromJSONOrNone(self, key, json):
        value = self._getValueFromJSONOrNone(key, json)
        if value != None:
            if StringUtils.isNotEmpty(value):
                try:
                    value = float(value)
                except Exception as e:
                    errorMessage = str(e)
                    self._logger.error(
                        "could not transform value '"
                        + str(value)
                        + "' for key '"
                        + key
                        + "' to float:"
                        + errorMessage
                    )
                    value = None
            else:
                value = None
        return value

    #  convert m to mm
    def _convertM2MM(self, value):
        if value == None or value == "":
            return 0.0
        floatValue = float(value)
        return floatValue * 1000.0

    def _sendCSVUploadStatusToClient(
        self,
        importStatus,
        currenLineNumber,
        backupFilePath,
        backupSnapshotFilePath,
        successMessages,
        errorCollection,
    ):
        self._sendDataToClient(
            dict(
                action="csvImportStatus",
                importStatus=importStatus,
                currenLineNumber=currenLineNumber,
                backupFilePath=backupFilePath,
                backupSnapshotFilePath=backupSnapshotFilePath,
                successMessages=successMessages,
                errorCollection=errorCollection,
            )
        )

    def _createSamplePrintModels(self):
        return [
            self._createSamplePrintModel(),
            self._createSamplePrintModel("MyBenchy.gcode"),
            self._createSamplePrintModel("MyThirdBenchy.gcode"),
        ]

    def _createSamplePrintModel(self, fileName="OllisBenchy.gcode"):
        p1 = PrintJobModel()
        p1.userName = "Olli"
        p1.printStatusResult = "success"
        p1.printStartDateTime = datetime.now()
        p1.printEndDateTime = datetime.now() + timedelta(minutes=123)
        p1.duration = (p1.printEndDateTime - p1.printStartDateTime).total_seconds()
        p1.fileName = fileName
        p1.filePathName = "/_archive/OllisBenchy.gcode"
        p1.fileSize = 123456
        p1.printedLayers = "45 / 45"
        p1.printedHeight = "0.4 / 23.8"
        p1.noteText = "Geiles Teil!!"

        t1 = TemperatureModel()
        t1.sensorName = "bed"
        t1.sensorValue = "53"
        p1.addTemperatureModel(t1)
        t2 = TemperatureModel()
        t2.sensorName = "tool0"
        t2.sensorValue = "210"
        p1.addTemperatureModel(t2)

        f1 = FilamentModel()
        f1.toolId = "tool0"
        f1.vendor = "Ollis-Factory"
        f1.spoolName = "My best spool"
        f1.material = "PLA"
        f1.diameter = 1.75
        f1.density = 1.24
        f1.usedLength = 1345.0
        f1.calculatedLength = 1456.0
        f1.usedWeight = 321.0
        f1.usedCost = 1.34
        p1.addFilamentModel(f1)

        f2 = FilamentModel()
        f2.toolId = "total"
        f2.vendor = "Ollis-Factory"
        f2.spoolName = "My best spool"
        f2.material = "PLA"
        f2.diameter = 1.75
        f2.density = 1.24
        f2.usedLength = 1345.0
        f2.calculatedLength = 1456.0
        f2.usedWeight = 321.0
        f2.usedCost = 1.34
        p1.addFilamentModel(f2)

        c1 = CostModel()
        c1.filamentCost = 3.123
        c1.electricityCost = 0.89
        c1.printerCost = 1.234
        c1.sparePartsCost = 0.42
        c1.otherCostLabel = "Delivery"
        c1.otherCost = 22.67
        c1.withDefaultSpoolValues = True
        p1.setCosts(c1)

        return p1

    ################################################### APIs

    def _canViewHistory(self):
        """Whether the current user may read the history.

        A permission in OctoPrint is satisfied only by an identity carrying every need it
        declares, and there is no "implies" relation between permissions: a VIEW that also
        listed the write role would AND the two, satisfying neither holder on its own. So
        the read routes ask for VIEW or for one of the write permissions, which is what
        keeps an EDIT_JOB/DELETE_JOB holder able to read the table even if an admin takes
        VIEW away from their group.
        """
        return (
            Permissions.PLUGIN_PRINTJOBHISTORYEXTENDED_VIEW.can()
            or Permissions.PLUGIN_PRINTJOBHISTORYEXTENDED_EDIT_JOB.can()
            or Permissions.PLUGIN_PRINTJOBHISTORYEXTENDED_DELETE_JOB.can()
        )

    ####################################################################   CONFIRM MESSAGE
    @octoprint.plugin.BlueprintPlugin.route("/confirmMessageDialog", methods=["PUT"])
    @no_firstrun_access
    def put_confirmMessageDialog(self):
        """Clear the pending message dialog so it is not shown again."""
        if not self._canViewHistory():
            return "Insufficient rights", 403

        self._settings.set([SettingsKeys.SETTINGS_KEY_MESSAGE_CONFIRM_DATA], None)
        self._settings.save()

        return flask.jsonify([])

    ###########################################################   CONFIRM PRINT JOB DIALOG
    # The dialog shown after a print was closed: do not show it again on the next page
    # load.
    @octoprint.plugin.BlueprintPlugin.route("/confirmPrintJobDialog", methods=["PUT"])
    @no_firstrun_access
    def put_confirmPrintJobDialog(self):
        """Clear the pending print job dialog so it is not shown again on the next page
        load.
        """
        if not self._canViewHistory():
            return "Insufficient rights", 403

        self._pendingDialogStore.clear()

        return flask.jsonify([])

    ############################################################   DEACTIVATE PLUGIN CHECK
    @octoprint.plugin.BlueprintPlugin.route("/deactivatePluginCheck", methods=["PUT"])
    @no_firstrun_access
    def put_pluginDependencyCheck(self):
        """Turn off the plugin dependency check; requires the settings permission."""
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403
        self._settings.set_boolean(
            [SettingsKeys.SETTINGS_KEY_PLUGIN_DEPENDENCY_CHECK], False
        )
        self._settings.save()

        return flask.jsonify([])

    ############################################################   LOAD STATISTIC BY QUERY
    @octoprint.plugin.BlueprintPlugin.route("/loadStatisticByQuery", methods=["GET"])
    @no_firstrun_access
    def get_statisticByQuery(self):
        """Return the statistics of the print jobs matching the query parameters."""

        if not self._canViewHistory():
            return "Insufficient rights", 403

        tableQuery = flask.request.values
        statistic = self._databaseManager.calculatePrintJobsStatisticByQuery(tableQuery)

        return flask.jsonify(statistic)

    ############################################################   COMPARE Slicer Settings
    @octoprint.plugin.BlueprintPlugin.route("/compareSlicerSettings/", methods=["GET"])
    @no_firstrun_access
    def get_compareSlicerSettings(self):
        """Compare the slicer settings of the given print jobs."""

        if not self._canViewHistory():
            return "Insufficient rights", 403

        if "databaseIds" in flask.request.values:
            selectedDatabaseIds = flask.request.values["databaseIds"]

            # selectedDatabaseIds = "21, 17"
            allJobsModels = self._databaseManager.loadSelectedPrintJobs(
                selectedDatabaseIds
            )

            slicerSettingssJobToCompareList = []
            for job in allJobsModels:
                settingsForCompare = SlicerSettingsService.SlicerSettingsJob()
                settingsForCompare.databaseId = job.databaseId
                settingsForCompare.fileName = job.fileName
                settingsForCompare.slicerSettingsAsText = job.slicerSettingsAsText

                slicerSettingssJobToCompareList.append(settingsForCompare)

            slicerService = SlicerSettingsService(self._logger)
            slicerSettingsExpressions = self._settings.get(
                [SettingsKeys.SETTINGS_KEY_SLICERSETTINGS_KEYVALUE_EXPRESSION]
            )
            if slicerSettingsExpressions != None and len(slicerSettingsExpressions) != 0:
                compareResult = slicerService.compareSlicerSettings(
                    slicerSettingssJobToCompareList, slicerSettingsExpressions
                )
                compoareResultAsJson = (
                    TransformSlicerSettings2JSON.transformSlicerSettingsCompareResult(
                        compareResult
                    )
                )

                return flask.jsonify(compoareResultAsJson)

        return flask.jsonify()

    #############################################################   LOAD ALL JOBS BY QUERY
    @octoprint.plugin.BlueprintPlugin.route(
        "/loadPrintJobHistoryByQuery", methods=["GET"]
    )
    @no_firstrun_access
    def get_printjobhistoryextendedByQuery(self):
        """Return a page of print jobs matching the filter and sort query parameters."""

        if not self._canViewHistory():
            return "Insufficient rights", 403

        tableQuery = flask.request.values
        allJobsModels = self._databaseManager.loadPrintJobsByQuery(tableQuery)
        # allJobsAsDict = self._convertPrintJobHistoryModelsToDict(allJobsModels)
        # selectedFile = self._file_manager.path_on_disk(fileLocation, selectedFilename)
        allJobsAsDict = TransformPrintJob2JSON.transformAllPrintJobModels(
            allJobsModels, self._file_manager
        )

        totalItemCount = self._databaseManager.countPrintJobsByQuery(tableQuery)
        return flask.jsonify(
            {"totalItemCount": totalItemCount, "allPrintJobs": allJobsAsDict}
        )

    #####################################################################   PRINT CALENDAR
    # mode "jobs" (month view): every job of the days plus the day summaries;
    # mode "days" (year view): the day summaries only, for up to a year.
    @octoprint.plugin.BlueprintPlugin.route("/loadPrintCalendar", methods=["GET"])
    @no_firstrun_access
    def get_printCalendar(self):
        """Return the print calendar data of the requested period."""
        if not self._canViewHistory():
            return "Insufficient rights", 403

        values = flask.request.values
        mode = values.get("mode", "jobs")
        try:
            if mode not in ("jobs", "days"):
                raise ValueError("unknown mode")
            startDay = PrintCalendar.parseDay(values.get("startDay"))
            endDay = PrintCalendar.parseDay(values.get("endDay"))
            PrintCalendar.checkSpan(
                startDay,
                endDay,
                PrintCalendar.MAX_JOBS_SPAN_DAYS
                if mode == "jobs"
                else PrintCalendar.MAX_DAYS_SPAN_DAYS,
            )
        except ValueError:
            return (
                "startDay and endDay must be days (YYYY-MM-DD), endDay not before "
                "startDay,"
                " mode jobs (at most 62 days) or days (at most 366 days)",
                400,
            )

        jobs, weights = self._databaseManager.loadCalendarJobs(
            startDay, endDay, values.get("instanceName", "all")
        )
        summaries = PrintCalendar.daySummaries(jobs, weights)
        result = {"days": summaries, "totals": PrintCalendar.totals(summaries)}
        if mode == "jobs":
            result["jobs"] = [
                PrintCalendar.jobEntry(job, weights.get(job.databaseId)) for job in jobs
            ]
        return flask.jsonify(result)

    #######################################################################   LOAD ONE JOB
    # The calendar only has the slim entries; the edit dialog needs the whole job.
    @octoprint.plugin.BlueprintPlugin.route(
        "/loadPrintJob/<int:databaseId>", methods=["GET"]
    )
    @no_firstrun_access
    def get_printJob(self, databaseId):
        """Return one print job as JSON.

        Args:
            databaseId: Id of the print job.
        """
        if not self._canViewHistory():
            return "Insufficient rights", 403

        allJobsModels = self._databaseManager.loadSelectedPrintJobs(str(databaseId))
        if len(allJobsModels) == 0:
            return "Print job not found", 404
        jobAsDict = TransformPrintJob2JSON.transformPrintJobModel(
            allJobsModels[0], self._file_manager
        )
        return flask.jsonify(jobAsDict)

    #################################################################   IS JOB REPRINTABLE
    # Whether this job's file can still be selected for printing. Asked when the edit
    # dialog opens, not for every row of the table: resolving it touches the disk, and a
    # table page would pay that per row for a button only the dialog shows.
    @octoprint.plugin.BlueprintPlugin.route(
        "/printJobReprintable/<int:databaseId>", methods=["GET"]
    )
    @no_firstrun_access
    def get_printjob_reprintable(self, databaseId):
        """Return whether the print job's file still exists and can be printed again.

        Args:
            databaseId: Id of the print job.
        """
        if not Permissions.PLUGIN_PRINTJOBHISTORYEXTENDED_EDIT_JOB.can():
            return "Insufficient rights", 403

        try:
            printJobModel = self._databaseManager.loadPrintJob(databaseId)
            if printJobModel == None:
                # The table was showing a job that has since been deleted. Not worth a
                # popup, the dialog just offers no selection.
                return self._buildReprintableResponse(databaseId, False, "", "missing")

            printJobPrintable = self._resolvePrintJobFile(printJobModel)
            return self._buildReprintableResponse(
                databaseId,
                printJobPrintable["isRePrintable"],
                printJobPrintable["fullFileLocation"],
                printJobPrintable["notReprintableReason"],
            )
        except Exception as e:
            # Never let this break the dialog - an unknown answer only means no selection.
            self._logger.exception(
                "Could not check if print job '"
                + str(databaseId)
                + "' is reprintable: "
                + str(e)
            )
            return self._buildReprintableResponse(databaseId, False, "", "unresolvable")

    def _buildReprintableResponse(
        self, databaseId, isRePrintable, fullFileLocation, notReprintableReason
    ):
        # the storage path is left out on purpose: the browser has no use for it and the
        # selection resolves it again anyway
        return flask.jsonify(
            {
                "databaseId": databaseId,
                "isRePrintable": isRePrintable,
                "fullFileLocation": fullFileLocation,
                "notReprintableReason": notReprintableReason,
            }
        )

    def _resolvePrintJobFile(self, printJobModel):
        return PrintJobUtils.isPrintJobReprintable(
            self._file_manager,
            printJobModel.fileOrigin,
            printJobModel.filePathName,
            printJobModel.fileName,
            self._logger,
        )

    ############################################################   SELECT JOB FOR PRINTING
    @octoprint.plugin.BlueprintPlugin.route(
        "/selectPrintJobForPrint/<int:databaseId>", methods=["PUT"]
    )
    @no_firstrun_access
    def put_select_printjob(self, databaseId):
        """Select the print job's file for printing; 404 if the job is gone.

        Args:
            databaseId: Id of the print job.
        """
        if not Permissions.PLUGIN_PRINTJOBHISTORYEXTENDED_EDIT_JOB.can():
            return "Insufficient rights", 403

        printJobModel = self._databaseManager.loadPrintJob(databaseId)
        if printJobModel == None:
            # PrintJob was deleted
            return self._selectionFailed(
                "PrintJob not in database anymore! Selection not possible.",
                "missing",
                404,
            )

        try:
            printJobPrintable = self._resolvePrintJobFile(printJobModel)
        except Exception as e:
            # The exception text can carry filesystem paths and backend internals, so it
            # goes to the log only; the client gets the reason code and a message without
            # detail.
            self._logger.exception(
                "Could not resolve the file of print job '"
                + str(databaseId)
                + "': "
                + str(e)
            )
            return self._selectionFailed(
                "Could not work out where this file is. See the log for details.",
                "unresolvable",
                409,
            )

        if printJobPrintable["isRePrintable"] == False:
            reason = printJobPrintable["notReprintableReason"]
            return self._selectionFailed(
                self._buildNotSelectableMessage(
                    reason, printJobPrintable["fullFileLocation"]
                ),
                reason,
                409,
            )

        # The file is kept by the printer for everything but local storage; since
        # OctoPrint 2.0 the sd-card and the connectors (Bambu, Klipper) are the same
        # destination.
        isPrinterHosted = PrintJobUtils.isPrinterHosted(printJobModel.fileOrigin)
        destination = (
            FileDestinations.PRINTER if isPrinterHosted else FileDestinations.LOCAL
        )
        # Only ever the storage path. The absolute one is for people to read: OctoPrint
        # 2.0 resolves it against the storage root and would look for it inside itself.
        storagePath = printJobPrintable["storagePath"]
        try:
            job = self._file_manager.create_job(
                destination, storagePath, owner=current_user.get_name()
            )
            self._printer.set_job(job)
        except Exception as e:
            # A connector that will not take the file, a file that vanished between the
            # check and here - the user gets told instead of a 500 with nothing in the
            # dialog.
            self._logger.exception(
                "Could not select '"
                + str(storagePath)
                + "' in '"
                + str(destination)
                + "': "
                + str(e)
            )
            return self._selectionFailed(
                "Could not select this file for printing. See the log for details.",
                "selectFailed",
                409,
            )

        return flask.jsonify({"databaseId": databaseId, "storagePath": storagePath})

    def _buildNotSelectableMessage(self, notReprintableReason, fullFileLocation):
        if notReprintableReason == "placeholder":
            return (
                "This print job has no file path - the printer never reported which "
                "file it was printing."
            )
        if notReprintableReason == "unresolvable":
            return "The storage could not work out where this file is: " + str(
                fullFileLocation
            )
        return "PrintJob not found in: " + str(fullFileLocation)

    # Says no to the browser and tells the user why. The status code matters: the dialog
    # closes on success and would otherwise throw away unsaved edits on a failed
    # selection.
    def _selectionFailed(self, message, reason, statusCode):
        self._logger.error(message)
        self._sendDataToClient(
            dict(
                action="errorPopUp", title="Print selection not possible", message=message
            )
        )
        return flask.jsonify({"error": message, "reason": reason}), statusCode

    #########################################################################   DELETE JOB
    @octoprint.plugin.BlueprintPlugin.route(
        "/removePrintJob/<int:databaseId>", methods=["DELETE"]
    )
    @no_firstrun_access
    def delete_printjob(self, databaseId):
        """Delete a print job with its snapshot; requires the delete permission.

        Args:
            databaseId: Id of the print job.
        """
        if not Permissions.PLUGIN_PRINTJOBHISTORYEXTENDED_DELETE_JOB.can():
            return "Insufficient rights", 403

        allJobsModels = []
        if "databaseIds" in flask.request.values:
            selectedDatabaseIds = flask.request.values["databaseIds"]
            allJobsModels = self._databaseManager.loadSelectedPrintJobs(
                selectedDatabaseIds
            )
        else:
            allJobsModels.append(self._databaseManager.loadPrintJob(databaseId))

        for printJob in allJobsModels:
            if printJob == None:
                continue
            self._databaseManager.deletePrintJob(printJob.databaseId)
            snapshotFilename = CameraManager.buildSnapshotFilename(
                printJob.printStartDateTime
            )
            self._cameraManager.deleteSnapshot(snapshotFilename)

        return flask.jsonify()

    #########################################################################   UPDATE JOB
    @octoprint.plugin.BlueprintPlugin.route(
        "/storePrintJob/<databaseId>", methods=["PUT"]
    )
    @no_firstrun_access
    def put_printjob(self, databaseId):
        """Update a print job from the request body; requires the edit permission.

        Args:
            databaseId: Id of the print job.
        """
        if not Permissions.PLUGIN_PRINTJOBHISTORYEXTENDED_EDIT_JOB.can():
            return "Insufficient rights", 403
        jsonData = request.json

        printJobModel = None
        oldStartDateTimeIfChanged = None
        newStartDateTime = None
        if databaseId == "null":
            printJobModel = PrintJobModel()

            filemanentModel = FilamentModel()
            filemanentModel.toolId = "total"
            printJobModel.addFilamentModel(filemanentModel)

            tempModel = TemperatureModel()
            tempModel.sensorName = "bed"
            printJobModel.addTemperatureModel(tempModel)

            tempModel = TemperatureModel()
            tempModel.sensorName = self._settings.get(
                [SettingsKeys.SETTINGS_KEY_DEFAULT_TOOL_ID]
            )
            printJobModel.addTemperatureModel(tempModel)

        else:
            printJobModel = self._databaseManager.loadPrintJob(databaseId)
            # check if the startDate is changed, if true -> change snapshot image as well
            currentStartDateTime = printJobModel.printStartDateTime
            # Same rule as for the stored value: the dialog shows the minute only, so an
            # untouched start time must not count as a change and rename the snapshot
            newStartDateTime = self._readDateTimeFromJson(
                "printStartDateTimeFormatted", jsonData, currentStartDateTime
            )
            changed = currentStartDateTime != newStartDateTime
            if changed:
                oldStartDateTimeIfChanged = currentStartDateTime
                try:
                    self._cameraManager.renameSnapshotFilename(
                        oldStartDateTimeIfChanged, newStartDateTime
                    )
                except Exception as error:
                    self._logger.error(error)
                    message = str(error)
                    self._sendDataToClient(
                        dict(
                            action="errorPopUp",
                            title="could not rename snapshot image to new startdatetime",
                            message=message,
                        )
                    )

        def imageRollbackHandler():
            if oldStartDateTimeIfChanged != None:
                # do rollback on snapshotimage filename
                try:
                    self._cameraManager.renameSnapshotFilename(
                        newStartDateTime, oldStartDateTimeIfChanged
                    )
                except Exception as error:
                    self._logger.error(error)
                    message = str(error)
                    self._sendDataToClient(
                        dict(
                            action="errorPopUp",
                            title="could not rename snapshot image to new startdatetime",
                            message=message,
                        )
                    )
                pass
            pass

        # transfer values from ui to the model
        self._updatePrintJobFromJson(printJobModel, jsonData)

        if databaseId == "null":
            self._databaseManager.insertPrintJob(printJobModel)
        else:
            self._databaseManager.updatePrintJob(
                printJobModel, imageRollbackHandler, withTemperatures=True
            )

        return flask.jsonify()

    ############################################################   FORCE CLOSE EDIT DIALOG
    @octoprint.plugin.BlueprintPlugin.route("/forceCloseEditDialog", methods=["PUT"])
    @no_firstrun_access
    def put_forceCloseEditDialog(self):
        """Tell all browsers to close the print job edit dialog."""

        if not Permissions.PLUGIN_PRINTJOBHISTORYEXTENDED_EDIT_JOB.can():
            return "Insufficient rights", 403

        # Inform all Browser to close the EditDialog
        self._sendDataToClient(dict(action="closeEditDialog"))

        return flask.jsonify()

    #######################################################################   GET SNAPSHOT
    @octoprint.plugin.BlueprintPlugin.route(
        "/printJobSnapshot/<string:snapshotFilename>", methods=["GET"]
    )
    @no_firstrun_access
    def get_snapshot(self, snapshotFilename):
        """Return a snapshot image.

        Args:
            snapshotFilename: Name of the snapshot.
        """
        if not self._canViewHistory():
            return "Insufficient rights", 403

        absoluteFilename = self._cameraManager.buildSnapshotFilenameLocation(
            snapshotFilename
        )
        return send_file(absoluteFilename, mimetype="image/png", max_age=86400)

    ######################################################################   TAKE SNAPSHOT
    @octoprint.plugin.BlueprintPlugin.route(
        "/takeSnapshot/<string:snapshotFilename>", methods=["PUT"]
    )
    @no_firstrun_access
    def put_snapshot(self, snapshotFilename):
        """Take a new snapshot with the camera.

        Args:
            snapshotFilename: Name of the snapshot.
        """
        if not Permissions.PLUGIN_PRINTJOBHISTORYEXTENDED_EDIT_JOB.can():
            return "Insufficient rights", 403
        self._cameraManager.takeSnapshot(snapshotFilename, self._sendErrorMessageToClient)
        return flask.jsonify({"snapshotFilename": snapshotFilename})

    ####################################################################   UPLOAD SNAPSHOT
    @octoprint.plugin.BlueprintPlugin.route(
        "/upload/snapshot/<string:snapshotFilename>", methods=["POST"]
    )
    @no_firstrun_access
    def post_snapshot(self, snapshotFilename):
        """Store an uploaded image as snapshot.

        Args:
            snapshotFilename: Name of the snapshot.
        """
        if not Permissions.PLUGIN_PRINTJOBHISTORYEXTENDED_EDIT_JOB.can():
            return "Insufficient rights", 403

        sourceLocation = self._uploadedFileLocation()
        if sourceLocation:
            # The name comes from the URL; the image must stay in the snapshot folder.
            targetLocation = resolvedInside(
                self._cameraManager.buildSnapshotFilenameLocation(
                    snapshotFilename, False
                ),
                self._cameraManager.getSnapshotFileLocation(),
            )
            if targetLocation is None:
                return flask.make_response("Invalid snapshot name", 400)
            shutil.move(sourceLocation, targetLocation)

        return flask.jsonify({"snapshotFilename": snapshotFilename})

    ####################################################################   DELETE SNAPSHOT
    @octoprint.plugin.BlueprintPlugin.route(
        "/deleteSnapshotImage/<string:snapshotFilename>", methods=["DELETE"]
    )
    @no_firstrun_access
    def delete_snapshot(self, snapshotFilename):
        """Delete a snapshot image; requires the delete permission.

        Args:
            snapshotFilename: Name of the snapshot.
        """
        if not Permissions.PLUGIN_PRINTJOBHISTORYEXTENDED_DELETE_JOB.can():
            return "Insufficient rights", 403

        self._cameraManager.deleteSnapshot(snapshotFilename)

        return flask.jsonify({"snapshotFilename": snapshotFilename})

    #############################################################   DOWNLOAD DATABASE-FILE
    @octoprint.plugin.BlueprintPlugin.route("/downloadDatabase", methods=["GET"])
    @no_firstrun_access
    def get_download_database(self):
        """Download the local SQLite database file; requires the settings permission."""
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403
        databaseFile = self._databaseManager.getDatabaseFileLocation()
        if not os.path.isfile(databaseFile):
            return flask.make_response("There is no local database file.", 404)

        return send_file(
            databaseFile,
            mimetype="application/octet-stream",
            download_name="printJobHistoryExtended.db",
            as_attachment=True,
        )

    ####################################################################   DELETE DATABASE
    @octoprint.plugin.BlueprintPlugin.route(
        "/deleteDatabase/<string:databaseType>", methods=["POST"]
    )
    @no_firstrun_access
    def delete_database(self, databaseType):
        """Delete the print jobs in a database; requires the settings permission.

        Args:
            databaseType: ``internal`` empties the local database, ``external`` deletes
                this instance's print jobs from the database given in the request.
        """
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403

        if databaseType == "internal":
            result = self._databaseManager.reCreateLocalDatabase()
        elif databaseType == "external":
            databaseSettings = self._buildDatabaseSettingsFromJson(request.json)
            databaseSettings.useExternal = True
            result = self._databaseManager.deleteOwnPrintJobs(databaseSettings)
        else:
            return flask.make_response("Unknown database", 404)
        return flask.jsonify({"metadata": result})

    ###########################################################   TEST DATABASE CONNECTION
    @octoprint.plugin.BlueprintPlugin.route("/testDatabaseConnection", methods=["PUT"])
    @no_firstrun_access
    def put_test_database_connection(self):
        """Test the given external database connection settings."""
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403
        jsonData = request.json
        databaseSettings = self._buildDatabaseSettingsFromJson(jsonData)

        errorMessage = self._databaseManager.testDatabaseConnection(databaseSettings)
        if errorMessage != None:
            return flask.jsonify(
                {"metadata": {"success": False, "errorMessage": errorMessage}}
            )

        # The connection works, so report the scheme version and job count in the same
        # round trip.
        metaData = self._databaseManager.loadDatabaseMetaInformations(databaseSettings)
        return flask.jsonify({"metadata": metaData})

    #############################################################   LOAD DATABASE METADATA
    @octoprint.plugin.BlueprintPlugin.route("/loadDatabaseMetaData", methods=["GET"])
    @no_firstrun_access
    def get_database_metadata(self):
        """Return the database metadata; requires the settings permission."""
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403
        return flask.jsonify(
            {"metadata": self._databaseManager.loadDatabaseMetaInformations(None)}
        )

    ######################################################################   COPY DATABASE
    @octoprint.plugin.BlueprintPlugin.route("/copyDatabase", methods=["POST"])
    @no_firstrun_access
    def post_copy_database(self):
        """Copy the print job data to the external database given in the request."""
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403
        jsonData = request.json
        databaseSettings = self._buildDatabaseSettingsFromJson(jsonData)

        result = self._databaseManager.copyPrintJobDataToExternalDatabase(
            databaseSettings
        )
        return flask.jsonify({"metadata": result})

    ############################################################   UPGRADE DATABASE SCHEME
    @octoprint.plugin.BlueprintPlugin.route("/upgradeDatabaseScheme", methods=["PUT"])
    @no_firstrun_access
    def put_upgrade_database_scheme(self):
        """Upgrade the database schema to the current version."""
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403
        return flask.jsonify({"metadata": self._databaseManager.upgradeDatabaseScheme()})

    ##############################################################   BACKUP BEFORE UPGRADE
    # Creates the .db copy of the local database. The frontend downloads it before
    # starting the scheme upgrade, so a failed migration can always be rolled back.
    @octoprint.plugin.BlueprintPlugin.route("/createDatabaseBackup", methods=["PUT"])
    @no_firstrun_access
    def put_create_database_backup(self):
        """Create a backup of the local database."""
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403
        return flask.jsonify(self._databaseManager.createLocalDatabaseBackup())

    # Serves a .db backup file created by /createDatabaseBackup.
    @octoprint.plugin.BlueprintPlugin.route(
        "/downloadDatabaseBackup/<string:backupFileName>", methods=["GET"]
    )
    @no_firstrun_access
    def get_download_database_backup(self, backupFileName):
        """Download a database backup file; the name may not leave the backup folder.

        Args:
            backupFileName: Name of the backup file.
        """
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403
        # The name comes back from the client, so it must not be able to walk out of the
        # folder.
        if backupFileName != os.path.basename(backupFileName):
            return flask.make_response("Invalid backup file name", 400)

        backupFilePath = os.path.join(
            os.path.dirname(self._databaseManager.getDatabaseFileLocation()),
            backupFileName,
        )
        if os.path.isfile(backupFilePath) == False:
            return flask.make_response("Backup file not found", 404)

        return send_file(
            backupFilePath,
            mimetype="application/octet-stream",
            download_name=backupFileName,
            as_attachment=True,
        )

    # Plain-SQL dump of the external MySQL database - the external counterpart of the .db
    # backup.
    @octoprint.plugin.BlueprintPlugin.route("/exportDatabaseDump", methods=["GET"])
    @no_firstrun_access
    def get_export_database_dump(self):
        """Download a dump of the external MySQL database."""
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403
        exportResult = self._databaseManager.exportMySQLDatabaseDump()
        if exportResult["success"] == False:
            return flask.make_response("Database dump export failed.", 400)

        fileName = (
            "printJobHistoryExtended-mysql-"
            + datetime.now().strftime("%Y%m%d-%H%M")
            + ".sql"
        )
        return flask.Response(
            exportResult["dump"],
            mimetype="application/sql",
            headers={"Content-Disposition": "attachment; filename=" + fileName},
        )

    ####################################################################   KNOWN INSTANCES
    @octoprint.plugin.BlueprintPlugin.route("/loadKnownInstances", methods=["GET"])
    @no_firstrun_access
    def get_known_instances(self):
        """Return the instance names in the database and the current instance's name."""
        if not self._canViewHistory():
            return "Insufficient rights", 403

        return flask.jsonify(
            {
                "instanceNames": self._databaseManager.loadKnownInstanceNames(),
                "currentInstanceName": self._databaseManager.getInstanceName(),
            }
        )

    def _buildDatabaseSettingsFromJson(self, jsonData):
        """Map the JSON sent by the settings dialog onto a DatabaseSettings carrier."""
        from octoprint_PrintJobHistoryExtended.DatabaseManager import DatabaseManager

        databaseSettings = DatabaseManager.DatabaseSettings()
        databaseSettings.useExternal = (
            self._getValueFromJSONOrNone(
                SettingsKeys.SETTINGS_KEY_DATABASE_USE_EXTERNAL, jsonData
            )
            == True
        )
        databaseSettings.type = self._getValueFromJSONOrNone(
            SettingsKeys.SETTINGS_KEY_DATABASE_TYPE, jsonData
        )
        databaseSettings.host = self._getValueFromJSONOrNone(
            SettingsKeys.SETTINGS_KEY_DATABASE_HOST, jsonData
        )
        databaseSettings.name = self._getValueFromJSONOrNone(
            SettingsKeys.SETTINGS_KEY_DATABASE_NAME, jsonData
        )
        databaseSettings.user = self._getValueFromJSONOrNone(
            SettingsKeys.SETTINGS_KEY_DATABASE_USER, jsonData
        )
        databaseSettings.password = self._getValueFromJSONOrNone(
            SettingsKeys.SETTINGS_KEY_DATABASE_PASSWORD, jsonData
        )

        port = self._getValueFromJSONOrNone(
            SettingsKeys.SETTINGS_KEY_DATABASE_PORT, jsonData
        )
        portAsInt = StringUtils.transformToIntOrNone(port)
        databaseSettings.port = portAsInt if portAsInt != None else 3306

        databaseSettings.fileLocation = self._databaseManager.getDatabaseFileLocation()
        return databaseSettings

    #############################################################   EXPORT DATABASE as CSV
    @octoprint.plugin.BlueprintPlugin.route(
        "/exportPrintJobHistory/<string:exportType>", methods=["GET"]
    )
    @no_firstrun_access
    def get_exportPrintJobHistoryData(self, exportType):
        """Export the print jobs matching the query as file.

        Args:
            exportType: Export format such as CSV.
        """

        if not self._canViewHistory():
            return "Insufficient rights", 403

        if exportType == "CSV":
            if "databaseIds" in flask.request.values:
                selectedDatabaseIds = flask.request.values["databaseIds"]
                allJobsModels = self._databaseManager.loadSelectedPrintJobs(
                    selectedDatabaseIds
                )
            elif "instanceName" in flask.request.values:
                # Export what the table currently shows, so the instance filter is
                # respected instead of silently exporting every instance's jobs.
                tableQuery = {
                    "sortColumn": flask.request.values.get(
                        "sortColumn", "printStartDateTime"
                    ),
                    "sortOrder": flask.request.values.get("sortOrder", "desc"),
                    "filterName": flask.request.values.get("filterName", "all"),
                    "instanceName": flask.request.values.get("instanceName", "all"),
                    "from": 0,
                    "to": 999999,
                }
                allJobsModels = self._databaseManager.loadPrintJobsByQuery(tableQuery)
            else:
                allJobsModels = self._databaseManager.loadAllPrintJobs()

            return Response(
                CSVExportImporter.transform2CSV(allJobsModels),
                mimetype="text/csv",
                headers={
                    "Content-Disposition": "attachment; "
                    "filename=OctoprintPrintJobHistory.csv"
                },
            )  # TODO add timestamp

        else:
            if exportType == "legacyPrintHistory":
                return self.exportPrintHistoryData()

            print("BOOOMM not supported type")
        pass

    @octoprint.plugin.BlueprintPlugin.route("/sampleCSV", methods=["GET"])
    @no_firstrun_access
    def get_sampleCSV(self):
        """Download a sample CSV file for the import."""

        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403

        allJobsModels = list()

        printModel = self._createSamplePrintModel()
        allJobsModels.append(printModel)

        # allJobsModels = self._databaseManager.loadAllPrintJobs()
        # allJobsDict = TransformPrintJob2JSON.transformAllPrintJobModels(allJobsModels)
        # csvContent = Transform2CSV.transform2CSV(allJobsDict)
        # csvContent = CSVExportImporter.transform2CSV(allJobsModels)

        return Response(
            CSVExportImporter.transform2CSV(allJobsModels),
            mimetype="text/csv",
            headers={
                "Content-Disposition": "attachment; filename=PrintJobHistory-SAMPLE.csv"
            },
        )

    ########################################################   UPLOAD CSV FILE (in Thread)

    def _processCSVUploadAsync(
        self,
        path,
        importCSVMode,
        databaseManager,
        cameraManager,
        backupFolder,
        sendCSVUploadStatusToClient,
        logger,
    ):
        errorCollection = list()

        # - parsing
        # - backup
        # - append or replace

        def updateParsingStatus(lineNumber):
            # importStatus, currenLineNumber, backupFilePath, backupSnapshotFilePath,
            # successMessages, errorCollection
            sendCSVUploadStatusToClient(
                "running", lineNumber, "", "", "", errorCollection
            )

        resultOfPrintJobs = CSVExportImporter.parseCSV(
            path, updateParsingStatus, errorCollection, logger
        )

        if len(errorCollection) != 0:
            successMessage = "Some error(s) occurs during parsing! No jobs imported!"
            sendCSVUploadStatusToClient(
                "finished", "", "", "", successMessage, errorCollection
            )
            return

        importModeText = "append"
        backupDatabaseFilePath = None
        backupSnapshotFilePath = None
        if len(resultOfPrintJobs) > 0:
            # we could import some jobs

            # - backup
            backupDatabaseFilePath = databaseManager.backupDatabaseFile(backupFolder)
            backupSnapshotFilePath = cameraManager.backupAllSnapshots(backupFolder)

            # - import mode append/replace
            if SettingsKeys.KEY_IMPORTCSV_MODE_REPLACE == importCSVMode:
                # delete old database and init a clean database
                databaseManager.reCreateDatabase()
                cameraManager.reCreateSnapshotFolder()

                importModeText = "fully replaced"

            # - insert all printjobs in database. One transaction for the whole import: a
            #   transaction per row means a network round trip per row, which is unusable
            #   against an external database.
            currentPrintJobNumber = 0
            with databaseManager.getDatabase().atomic():
                for printJob in resultOfPrintJobs:
                    currentPrintJobNumber = currentPrintJobNumber + 1
                    updateParsingStatus(currentPrintJobNumber)
                    databaseManager.insertPrintJob(printJob)
                    # print(printJob)
            pass
        else:
            errorCollection.append("Nothing to import!")

        successMessage = ""
        if len(errorCollection) == 0:
            successMessage = (
                "All data is successful "
                + importModeText
                + " with '"
                + str(len(resultOfPrintJobs))
                + "' print jobs."
            )
        else:
            successMessage = (
                "Some error(s) occurs! Maybe you need to manually rollback the database!"
            )

        if backupDatabaseFilePath == None:
            # No file backup exists when an external database is in use.
            backupDatabaseFilePath = ""

        sendCSVUploadStatusToClient(
            "finished",
            "",
            backupDatabaseFilePath,
            backupSnapshotFilePath,
            successMessage,
            errorCollection,
        )
        pass

    @octoprint.plugin.BlueprintPlugin.route("/importCSV", methods=["POST"])
    @no_firstrun_access
    def post_csvUpload(self):
        """Import print jobs from an uploaded CSV file."""
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403

        sourceLocation = self._uploadedFileLocation()
        if sourceLocation:
            importMode = flask.request.form["importCSVMode"]

            # because we process in separate thread we need to create our own temp file,
            # the uploaded temp file will be deleted after this request-call
            archive = tempfile.NamedTemporaryFile(delete=False)
            archive.close()
            shutil.copy(sourceLocation, archive.name)
            sourceLocation = archive.name

            thread = threading.Thread(
                target=self._processCSVUploadAsync,
                args=(
                    sourceLocation,
                    importMode,
                    self._databaseManager,
                    self._cameraManager,
                    self.get_plugin_data_folder(),
                    self._sendCSVUploadStatusToClient,
                    self._logger,
                ),
            )
            thread.daemon = True
            thread.start()

            # targetLocation =
            #     self._cameraManager.buildSnapshotFilenameLocation(snapshotFilename,
            #     False)
            # os.rename(sourceLocation, targetLocation)
            pass
        else:
            return flask.make_response(
                "Invalid request, neither a file nor a path of a file to restore "
                "provided",
                400,
            )

        return flask.jsonify(started=True)

    ################################################### EXPORT of PrintHistory.db - Plugin
    # @octoprint.plugin.BlueprintPlugin.route("/exportPrintHistory", methods=["GET"])
    def exportPrintHistoryData(self):
        """Read the jobs of the old PrintHistory plugin's database (route disabled)."""

        allJobsModels = list()

        history_db_path = self.get_plugin_data_folder() + "/../printhistory/history.db"

        conn = sqlite3.connect(history_db_path)
        cur = conn.cursor()
        cur.execute("SELECT * FROM print_history ORDER BY timestamp")

        for row in cur.fetchall():
            printJob = PrintJobModel()
            filamentModel = FilamentModel()
            isFilamentValuesPresent = False
            for i, value in enumerate(row):
                # id, fileName, note, spool, filamentVolume (float), filamentLength
                # (float), printTime (float), success (int), timestamp (float), user
                # (unicode), parameters (json-string)
                fieldName = cur.description[i][0]
                if fieldName == "fileName":
                    printJob.fileName = value
                    continue
                if fieldName == "note":
                    printJob.noteText = value
                    continue
                if fieldName == "spool":
                    isFilamentValuesPresent = True
                    filamentModel.spoolName = value
                    continue
                if fieldName == "filamentVolume":
                    # isFilamentValuesPresent = True
                    # filamentModel.spoolName = value
                    continue  # just ignore
                if fieldName == "filamentLength":
                    isFilamentValuesPresent = True
                    filamentModel.usedLength = value
                    filamentModel.calculatedLength = value
                    continue
                if fieldName == "printTime":
                    printJob.duration = int(value)
                    continue
                if fieldName == "success":
                    if value == 1:
                        printJob.printStatusResult = "success"
                    else:
                        printJob.printStatusResult = "failed"
                    continue
                if fieldName == "timestamp":
                    startPrintDataTime = datetime.fromtimestamp(value)
                    printJob.printStartDateTime = startPrintDataTime
                    continue
                if fieldName == "user":
                    printJob.userName = value
                    continue

                if fieldName == "parameters":
                    continue  # just ignore
                pass

            if isFilamentValuesPresent == True:
                filamentModel.toolId = "total"
                printJob.addFilamentModel(filamentModel)

            # Calculate endtime
            endDateTime = printJob.printStartDateTime + timedelta(
                seconds=printJob.duration
            )
            printJob.printEndDateTime = endDateTime

            allJobsModels.append(printJob)
        # history_dict = [dict(
        #                       (cur.description[i][0], value) \
        #                    for i, value in enumerate(row)
        #                   ) for row in cur.fetchall()]

        conn.close()

        return Response(
            CSVExportImporter.transform2CSV(allJobsModels),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=PrintHistory.csv"},
        )

    #################################################################### PRINTJOB - REPORT
    @octoprint.plugin.BlueprintPlugin.route(
        "/singlePrintJobReport/<databaseId>", methods=["GET"]
    )
    @no_firstrun_access
    def get_createSinglePrintJobReport(self, databaseId):
        """Render the report of one print job from the report template.

        Args:
            databaseId: Id of the print job.
        """

        if not self._canViewHistory():
            return "Insufficient rights", 403

        if databaseId == "sample":
            printJobModel = self._createSamplePrintModel()
        else:
            printJobModel = self._databaseManager.loadPrintJob(databaseId)

        if printJobModel == None:
            # PrintJob was deleted
            message = "PrintJob not in database anymore! PrintReport not possible."
            self._logger.error(message)
            self._sendDataToClient(
                dict(
                    action="errorPopUp",
                    title="Print selection not possible",
                    message=message,
                )
            )
            return flask.jsonify()

        reportHtmlTemplate = self._loadPrintJobReportTemplateContent("single")

        printJobModelAsJson = TransformPrintJob2JSON.transformPrintJobModel(
            printJobModel, self._file_manager, False
        )
        # printJobModelAsJson = {
        #   "Hallo": "du"
        # }
        printJobModelAsJsonString = json.dumps(
            printJobModelAsJson, indent=1, sort_keys=True, default=str
        )
        printJobModelAsJsonDict = json.loads(printJobModelAsJsonString)
        # print(printJobModelAsJsonString)
        # send rendered report to browser
        return Response(
            # flask.render_template("singlePrintJobReport.jinja2"),
            flask.render_template_string(
                reportHtmlTemplate,
                reportCreationTime=datetime.now(),
                printJobModel=printJobModel,
                hallo="welt",
                printJobModelAsJson=printJobModelAsJsonDict,
            ),
            mimetype="text/html",
            # headers={'Content-Disposition': 'attachment;
            #     filename=PrintJobHistory-SAMPLE.csv'}
        )

    @octoprint.plugin.BlueprintPlugin.route("/multiPrintJobReport", methods=["GET"])
    @no_firstrun_access
    def get_createMultiPrintJobReport(self):
        """Render the report of several print jobs from the report template."""

        if not self._canViewHistory():
            return "Insufficient rights", 403

        tableQuery = flask.request.values.to_dict()
        allPrintJobModels = []
        if "sample" in tableQuery:
            allPrintJobModels = self._createSamplePrintModels()
        else:
            # tableQuery or multiple databaseIds
            if "databaseIds" in tableQuery:
                selectedDatabaseIds = tableQuery["databaseIds"]
                # selectedDatabaseIds = "21, 17"
                allPrintJobModels = self._databaseManager.loadSelectedPrintJobs(
                    selectedDatabaseIds
                )
            else:
                # always load all print jobs
                tableQuery["from"] = 0
                tableQuery["to"] = 99999
                allPrintJobModels = self._databaseManager.loadPrintJobsByQuery(tableQuery)

        if len(allPrintJobModels) == 0:
            # PrintJob was deleted
            message = "PrintJobs not in database anymore! PrintReport not possible."
            self._logger.error(message)
            self._sendDataToClient(
                dict(
                    action="errorPopUp",
                    title="Print selection not possible",
                    message=message,
                )
            )
            return flask.jsonify()

        # build mulit-page report
        reportHtmlTemplate = self._loadPrintJobReportTemplateContent("multi")

        allJobsAsDict = TransformPrintJob2JSON.transformAllPrintJobModels(
            allPrintJobModels, self._file_manager, False
        )

        # allPrintJobModelAsJson =
        #     TransformPrintJob2JSON.transformPrintJobModel(printJobModel,
        #     self._file_manager, False)
        # printJobModelAsJson = {
        #   "Hallo": "du"
        # }
        printJobModelAsJsonString = json.dumps(
            allJobsAsDict, indent=1, sort_keys=True, default=str
        )
        printJobModelAsJsonDict = json.loads(printJobModelAsJsonString)
        # print(printJobModelAsJsonString)
        # send rendered report to browser
        return Response(
            # flask.render_template("singlePrintJobReport.jinja2"),
            flask.render_template_string(
                reportHtmlTemplate,
                reportCreationTime=datetime.now(),
                allPrintJobModels=allPrintJobModels,
                hallo="welt",
                printJobModelAsJson=printJobModelAsJsonDict,
            ),
            mimetype="text/html",
            # headers={'Content-Disposition': 'attachment;
            #     filename=PrintJobHistory-SAMPLE.csv'}
        )

    #################################################### PRINTJOB - UPLOAD REPORT Template
    @octoprint.plugin.BlueprintPlugin.route(
        "/uploadPrintJobReport/<reportType>", methods=["POST"]
    )
    @no_firstrun_access
    def post_uploadPrintJobReportTemplate(self, reportType):
        """Upload a custom report template.

        Args:
            reportType: Report kind (single or multi job).
        """
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403

        result = True
        targetFilename = "unknown"
        sourceLocation = self._uploadedFileLocation()
        if sourceLocation:
            try:
                # setup target
                now = datetime.now()
                currentDate = now.strftime("%Y%m%d-%H%M")
                # "singleReportTemplate-20210604.jinja2"
                if reportType == "multi":
                    targetFilename = "multiReportTemplate-" + currentDate + ".jinja2"
                else:
                    targetFilename = "singleReportTemplate-" + currentDate + ".jinja2"
                targetLocation = self._getPrintJobReportTemplateLocation(targetFilename)
                shutil.move(sourceLocation, targetLocation)

                if reportType == "multi":
                    self._settings.set(
                        [SettingsKeys.SETTINGS_KEY_MULTI_PRINTJOB_REPORT_TEMPLATENAME],
                        targetFilename,
                    )
                else:
                    self._settings.set(
                        [SettingsKeys.SETTINGS_KEY_SINGLE_PRINTJOB_REPORT_TEMPLATENAME],
                        targetFilename,
                    )
                self._settings.save()
            except Exception as e:
                errorMessage = "Error during upload report template !!!! See log file."
                self._logger.error(errorMessage)
                self._logger.exception(e)

                self._sendDataToClient(
                    dict(
                        action="errorPopUp",
                        title="Could not upload Report Template",
                        message=errorMessage,
                    )
                )
                result = False

        return flask.jsonify(printJobTemplateName=targetFilename, result=result)

    ################################################## PRINTJOB - DWONLOAD REPORT Template
    @octoprint.plugin.BlueprintPlugin.route(
        "/downloadPrintJobReportTemplate/<reportType>", methods=["GET"]
    )
    @no_firstrun_access
    def get_download_printJobReportTemplate(self, reportType):
        """
        :param reportType: single or multi
        :return:
        """
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403

        reportHtmlTemplate = self._loadPrintJobReportTemplateContent(reportType)
        # send rendered report to browser
        return Response(
            reportHtmlTemplate,
            mimetype="text/html",
            headers={
                "Content-Disposition": "attachment; filename="
                + reportType
                + "PrintJobReport-Template.jinja2"
            },
        )

    def _loadPrintJobReportTemplateContent(self, reportType):
        reportHtmlTemplate = (
            "<h1>Something was wrong!!! Please take a look into the octoprint.log</h1>"
        )
        try:
            pluginBaseFolder = self._basefolder
            currentReportTemplate = ""
            if reportType == "single":
                currentReportTemplate = self._settings.get(
                    [SettingsKeys.SETTINGS_KEY_SINGLE_PRINTJOB_REPORT_TEMPLATENAME]
                )
                if (
                    SettingsKeys.SETTINGS_DEFAULT_VALUE_SINGLE_PRINTJOB_REPORT_TEMPLATENAME  # noqa: E501
                    == currentReportTemplate
                ):
                    # load defaultReportTemplate
                    reportTemplateLocation = (
                        pluginBaseFolder
                        + "/templates/PrintJobHistoryExtended_"
                        + SettingsKeys.SETTINGS_DEFAULT_VALUE_SINGLE_PRINTJOB_REPORT_TEMPLATENAME  # noqa: E501
                        + ".jinja2"
                    )
                else:
                    # load custom template
                    reportTemplateLocation = self._getPrintJobReportTemplateLocation(
                        currentReportTemplate
                    )
            else:
                currentReportTemplate = self._settings.get(
                    [SettingsKeys.SETTINGS_KEY_MULTI_PRINTJOB_REPORT_TEMPLATENAME]
                )
                if (
                    SettingsKeys.SETTINGS_DEFAULT_VALUE_MULTI_PRINTJOB_REPORT_TEMPLATENAME
                    == currentReportTemplate
                ):
                    # load defaultReportTemplate
                    reportTemplateLocation = (
                        pluginBaseFolder
                        + "/templates/PrintJobHistoryExtended_"
                        + SettingsKeys.SETTINGS_DEFAULT_VALUE_MULTI_PRINTJOB_REPORT_TEMPLATENAME  # noqa: E501
                        + ".jinja2"
                    )
                else:
                    # load custom template
                    reportTemplateLocation = self._getPrintJobReportTemplateLocation(
                        currentReportTemplate
                    )

            # read template
            file = open(reportTemplateLocation)
            reportHtmlTemplate = file.read()
            file.close()
        except Exception as e:
            self._logger.error("Error during loading the report template !!!!")
            self._logger.exception(e)

        return reportHtmlTemplate

    def _uploadedFileLocation(self):
        """Temp file of the request's "file" upload, or None.

        OctoPrint stores uploads in the system temp folder and passes their path as a form
        field; a path anywhere else did not come from OctoPrint.
        """
        key = "file." + self._settings.global_get(["server", "uploads", "pathSuffix"])
        location = flask.request.values.get(key)
        if not location:
            return None
        return resolvedInside(location, tempfile.gettempdir())

    def _getPrintJobReportTemplateLocation(self, reportTemplateFilename):
        pluginDataBaseFolder = self.get_plugin_data_folder()
        reportFolderName = "/reportTemplates/"
        reportFolderLocation = pluginDataBaseFolder + reportFolderName
        if not os.path.exists(reportFolderLocation):
            os.makedirs(reportFolderLocation)
        reportTemplateLocation = reportFolderLocation + reportTemplateFilename
        return reportTemplateLocation

    ##################################################### PRINTJOB - RESET REPORT Template
    @octoprint.plugin.BlueprintPlugin.route(
        "/resetPrintJobReportTemplate/<reportType>", methods=["PUT"]
    )
    @no_firstrun_access
    def put_resetPrintJobReportTemplate(self, reportType):
        """Reset a report template to the default.

        Args:
            reportType: Report kind (single or multi job).
        """
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403
        defaultReportTemplateName = ""

        if reportType == "multi":
            self._settings.set(
                [SettingsKeys.SETTINGS_KEY_MULTI_PRINTJOB_REPORT_TEMPLATENAME],
                SettingsKeys.SETTINGS_DEFAULT_VALUE_MULTI_PRINTJOB_REPORT_TEMPLATENAME,
            )
            defaultReportTemplateName = (
                SettingsKeys.SETTINGS_DEFAULT_VALUE_MULTI_PRINTJOB_REPORT_TEMPLATENAME
            )
        else:
            self._settings.set(
                [SettingsKeys.SETTINGS_KEY_SINGLE_PRINTJOB_REPORT_TEMPLATENAME],
                SettingsKeys.SETTINGS_DEFAULT_VALUE_SINGLE_PRINTJOB_REPORT_TEMPLATENAME,
            )
            defaultReportTemplateName = (
                SettingsKeys.SETTINGS_DEFAULT_VALUE_SINGLE_PRINTJOB_REPORT_TEMPLATENAME
            )

        self._settings.save()

        return flask.jsonify(result=True, printJobTemplateName=defaultReportTemplateName)

    ###################################################################   LEGACY MIGRATION
    # Adopting the data of a previous "PrintJobHistory" install. Implemented in the plugin
    # class; these routes only expose it.

    @octoprint.plugin.BlueprintPlugin.route("/legacyMigrationStatus", methods=["GET"])
    @no_firstrun_access
    def get_legacyMigrationStatus(self):
        """Return the state of the migration from the legacy PrintJobHistory plugin."""
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403

        legacyDataFolder = self._getLegacyDataFolder()
        return flask.jsonify(
            available=self._isLegacyMigrationAvailable(),
            done=self._isLegacyMigrationDone(),
            hasSettings=self._hasLegacySettings(),
            dataFolder=legacyDataFolder,
            files=self._getLegacyFileEntries(),
            databaseUndoAvailable=self._isLegacyMigrationUndoAvailable("database"),
            settingsUndoAvailable=self._isLegacyMigrationUndoAvailable("settings"),
            restartRequired=self._isRestartRequired(),
        )

    @octoprint.plugin.BlueprintPlugin.route("/legacyDatabasePreview", methods=["GET"])
    @no_firstrun_access
    def get_legacyDatabasePreview(self):
        """Return a preview of the legacy plugin's database."""
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403

        legacyDataFolder = self._getLegacyDataFolder()
        if legacyDataFolder is None:
            return flask.jsonify(readable=False, jobCount=0, jobs=[], moreJobs=0)
        databaseFile = os.path.join(legacyDataFolder, "printJobHistory.db")
        return flask.jsonify(self._readLegacyDatabasePreview(databaseFile))

    @octoprint.plugin.BlueprintPlugin.route("/legacySettingsComparison", methods=["GET"])
    @no_firstrun_access
    def get_legacySettingsComparison(self):
        """Compare the legacy plugin's settings with the current ones."""
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403

        return flask.jsonify(settings=self._getLegacySettingsComparison())

    @octoprint.plugin.BlueprintPlugin.route("/migrateFromLegacy", methods=["PUT"])
    @no_firstrun_access
    def put_migrateFromLegacy(self):
        """Migrate the data from the legacy plugin's database."""
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403
        jsonData = request.json if request.is_json else {}
        result = self._performLegacyMigration(
            overwriteExisting=jsonData.get("overwriteExisting", False),
            includeSettings=jsonData.get("includeSettings", True),
            fileNames=jsonData.get("fileNames", None),
        )
        # a conflict is a decision for the user to make, not a server error
        return flask.jsonify(result), (
            200 if result["success"] else 409 if result.get("conflict") else 500
        )

    @octoprint.plugin.BlueprintPlugin.route("/applyLegacySettings", methods=["PUT"])
    @no_firstrun_access
    def put_applyLegacySettings(self):
        """Apply the selected settings of the legacy plugin."""
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403
        jsonData = request.json if request.is_json else {}
        keys = jsonData.get("keys", [])
        result = self._applyLegacySettings(keys)
        return flask.jsonify(result), (200 if result["success"] else 400)

    @octoprint.plugin.BlueprintPlugin.route(
        "/undoLegacyMigration/<undoKind>", methods=["PUT"]
    )
    @no_firstrun_access
    def put_undoLegacyMigration(self, undoKind):
        """Undo the legacy migration of the database or the settings.

        Args:
            undoKind: ``database`` or ``settings``.
        """
        if not Permissions.SETTINGS.can():
            return "Insufficient rights", 403
        if undoKind not in ("database", "settings"):
            return flask.jsonify(success=False, errorMessage="Unknown undo kind."), 400
        result = self._undoLegacyMigration(undoKind)
        return flask.jsonify(result), (200 if result["success"] else 400)
