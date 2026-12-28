/**
 * View model of Print Job History Extended: print job table, dialogs, settings and the
 * messages from the server.
 *
 * Author: Ajimaru, based on work of OllisGit and vojtakaniok
 * License: AGPLv3
 */

/**
 * Why the local print jobs cannot be copied into an external database. What is wrong with
 * the local database comes first: nobody should delete the external print jobs for a copy
 * that is not possible anyway.
 *
 * @param {Object} numbers - `localJobs`, `localScheme`, `pluginScheme`, `externalScheme`
 *     and `ownExternalJobs`, the external jobs stored under `instanceName`; `-` stands for
 *     a database without the tables of the plugin. `localError`: why the local database
 *     could not be read. `externalInUse`: this OctoPrint already works with the external
 *     database.
 * @returns {string} The reason, empty if they can be copied.
 */
function printJobHistoryExtendedCopyProblem(numbers) {
    var localScheme = Number(numbers.localScheme);
    var externalScheme = Number(numbers.externalScheme);
    var pluginScheme = Number(numbers.pluginScheme);
    if (numbers.localError) {
        return gettext(
            "The local database could not be read, so its print jobs cannot be copied."
        );
    }
    if (!(Number(numbers.localJobs) > 0)) {
        return gettext("There are no local print jobs to copy.");
    }
    if (localScheme < pluginScheme) {
        return gettext(
            "The local database has an older scheme than this plugin. Select it and save the settings to upgrade it first."
        );
    }
    if (localScheme > pluginScheme) {
        return gettext("The local database has a newer scheme than this plugin.");
    }
    if (Number(numbers.ownExternalJobs) > 0) {
        var text = _.sprintf(
            gettext(
                "The external database already holds print jobs of %(name)s, so the local ones cannot be copied into it."
            ),
            {name: numbers.instanceName}
        );
        // An instance using the external database finds its own print jobs there.
        return numbers.externalInUse
            ? text
            : text +
                  " " +
                  gettext(
                      "If they are from another OctoPrint, enter a different name above and save the settings first."
                  );
    }
    if (externalScheme < pluginScheme || externalScheme > pluginScheme) {
        return _.sprintf(
            gettext(
                "The local print jobs can only be copied into scheme version %(version)s."
            ),
            {version: pluginScheme}
        );
    }
    return "";
}

/**
 * The message for a failed database connection. The server sends the reason in English; the
 * catalog has every sentence of its ErrorMessages.py.
 *
 * @param {string} reason - Reason from the server.
 * @returns {string} The message in the language of the browser.
 */
function printJobHistoryExtendedConnectionError(reason) {
    return _.sprintf(gettext("Connection failed: %(error)s"), {
        error: reason ? gettext(reason) : ""
    });
}

/**
 * The PNotify options of a notification. Title and text are shown as plain text: they can hold
 * file names, and everyone who may edit a print job can change those.
 *
 * @param {string} popupType - PNotify type.
 * @param {string} popupTitle - Title.
 * @param {string} message - Text.
 * @param {boolean} [hide=false] - Hide it after a while.
 * @returns {Object} The options; `addclass` is the same for the same notification.
 */
function printJobHistoryExtendedPopUpOptions(popupType, popupTitle, message, hide) {
    var title = popupType.toUpperCase() + ": " + popupTitle;
    return {
        title: "PJH:" + title,
        title_escape: true,
        text: message,
        text_escape: true,
        type: popupType,
        hide: !!hide,
        addclass: (title + message).replace(/([^a-z0-9]+)/gi, "-")
    };
}

$(function () {
    "use strict";

    ////////////////////////////////////////////////////////////
    //    function formatFilamentLength(length){
    //        var pattern = "%.02fm"
    //        var result = _.sprintf(pattern, length)
    //        return result
    //    }

    var global = this;
    global.componentFactory = new PrintJobComponentFactory();

    dayjs.extend(window.dayjs_plugin_customParseFormat);

    // Helper
    /**
     * Parse a float, falling back to 0.
     *
     * @param {*} floatNumber - Value.
     * @returns {number} Number.
     */
    var toFloatOrZero = function (floatNumber) {
        var result = 0.0;
        try {
            result = parseFloat(floatNumber);
            if (Number.isNaN(result)) {
                return 0.0;
            }
        } catch (e) {
            result = 0.0;
        }
        return result;
    };

    ////////////////////////////////////////////////////////////
    /**
     * One print job of the table, with observables for every field.
     *
     * @constructor
     * @param {Object} data - Print job as sent by the server.
     */
    var PrintJobItem = function (data) {
        // "self" without var overwrote the browser's own window.self, which must point at
        // window: that broke other plugins on the page as soon as this tab was opened once.
        // It also made every table row share one reference, so the cost subscriptions below
        // wrote into whichever row was built last.
        var self = this;
        // Init Item
        this.databaseId = ko.observable();
        this.userName = ko.observable();
        this.fileName = ko.observable();
        this.filePathName = ko.observable();
        this.fileSize = ko.observable();
        this.fileSizeFormatted = ko.observable();

        var printStartDateTimeViewModel = global.componentFactory.createDateTimePicker(
            "printStartDateTimeExtended-picker"
        );
        this.printStartDateTimeFormatted = printStartDateTimeViewModel.currentDateTime;
        this.printStartDateTime = ko.observable();
        //		this.printStartDateTimeFormatted = ko.observable();

        var printEndDateTimeViewModel = global.componentFactory.createDateTimePicker(
            "printEndDateTimeExtended-picker"
        );
        this.printEndDateTimeFormatted = printEndDateTimeViewModel.currentDateTime;
        this.printEndDateTime = ko.observable();
        //		this.printEndDateTimeFormatted = ko.observable();

        this.printStatusResult = ko.observable();
        this.duration = ko.observable();
        this.durationFormatted = ko.observable();
        this.noteText = ko.observable();
        this.noteDeltaFormat = ko.observable();
        this.noteHtml = ko.observable();
        this.printedLayers = ko.observable();
        this.printedHeight = ko.observable();
        this.temperatureBed = ko.observable();
        this.temperatureNozzle = ko.observable();

        //        this.usedSpoolManagerPlugin = ko.observable();
        //        this.spoolItem = ko.observable();
        this.diameter = ko.observable();
        this.density = ko.observable();
        this.material = ko.observable();
        this.vendor = ko.observable();
        this.spoolName = ko.observable();
        this.weight = ko.observable();
        this.usedLengthFormatted = ko.observable();
        this.calculatedLengthFormatted = ko.observable();
        this.usedWeight = ko.observable(""); // empty string, because length-check is needed in PringHistory_tab.jinja2
        this.usedCost = ko.observable();

        // Tab costs
        self.totalCosts = ko.observable();
        self.filamentCost = ko.observable();
        self.electricityCost = ko.observable();
        self.printerCost = ko.observable();
        // Spare parts worn by the job, from MaintenanceManagerProPlus or typed in.
        self.sparePartsCost = ko.observable();
        self.otherCostLabel = ko.observable();
        self.otherCost = ko.observable();
        this.currencySymbol = ko.observable();
        this.withDefaultSpoolValues = ko.observable();

        /** Recalculate the total costs from the single costs. */
        var recalculateTotalCosts = function () {
            var filamentCost = toFloatOrZero(self.filamentCost());
            var electricityCost = toFloatOrZero(self.electricityCost());
            var printerCost = toFloatOrZero(self.printerCost());
            var sparePartsCost = toFloatOrZero(self.sparePartsCost());
            var otherCost = toFloatOrZero(self.otherCost());
            var newTotal = (
                filamentCost +
                electricityCost +
                printerCost +
                sparePartsCost +
                otherCost
            ).toFixed(2);
            self.totalCosts(newTotal);
        };

        this.filamentCost.subscribe(recalculateTotalCosts);
        this.electricityCost.subscribe(recalculateTotalCosts);
        this.printerCost.subscribe(recalculateTotalCosts);
        this.sparePartsCost.subscribe(recalculateTotalCosts);
        this.otherCost.subscribe(recalculateTotalCosts);

        this.snapshotFilename = ko.observable();
        this.slicerSettingsAsText = ko.observable();
        this.technicalLog = ko.observable();
        // JSON report of MaintenanceManagerProPlus, filled by the server
        this.maintenanceReport = ko.observable();

        this.isMultiToolPrint = ko.observable(false);
        this.isCostsAvailable = ko.observable(false);
        this.isRePrintable = ko.observable(false);
        this.fullFileLocation = ko.observable();
        /*
        this.successful = ko.computed(function() {
            return this.success() == 1;
        }, this);
        this.filamentUsage = ko.computed(self.formatFilament, this);
        this.formattedDate = ko.computed(function () {
            return formatDate(this.timestamp());
        }, this);

*/
        // Fill Item with data
        this.update(data);
    };

    /**
     * Fills the observables from a server answer.
     *
     * @param {Object} data - Print job as sent by the server.
     */
    PrintJobItem.prototype.update = function (data) {
        var updateData = data || {};

        this.databaseId(updateData.databaseId);
        this.userName(updateData.userName);
        this.fileName(updateData.fileName);
        this.filePathName(updateData.filePathName);
        this.fileSize(updateData.fileSize);
        this.fileSizeFormatted(updateData.fileSizeFormatted);
        this.printStartDateTime(updateData.printStartDateTime);
        this.printEndDateTime(updateData.printEndDateTime);
        this.printStartDateTimeFormatted(updateData.printStartDateTimeFormatted);
        this.printEndDateTimeFormatted(updateData.printEndDateTimeFormatted);
        this.printStatusResult(updateData.printStatusResult);
        this.duration(updateData.duration);
        this.durationFormatted(updateData.durationFormatted);
        this.noteText(updateData.noteText);
        this.noteDeltaFormat(updateData.noteDeltaFormat);
        if (updateData.noteHtml != null) {
            this.noteHtml(updateData.noteHtml);
        } else {
            // Plain text as HTML: escaped, line breaks kept.
            this.noteHtml(
                updateData.noteText == null
                    ? updateData.noteText
                    : _.escape(updateData.noteText).replace(/\r?\n/g, "<br>")
            );
        }

        this.printedLayers(updateData.printedLayers);
        this.printedHeight(updateData.printedHeight);

        // Flatten all relations
        // Temperature
        var tempDataArray = updateData["temperatureModels"];
        // Just grab the first value
        if (tempDataArray != null && tempDataArray.length >= 2) {
            this.temperatureBed(tempDataArray[0].sensorValue);
            this.temperatureNozzle(tempDataArray[1].sensorValue);
        } else {
            this.temperatureBed(updateData.temperatureBed);
            this.temperatureNozzle(updateData.temperatureNozzle);
        }

        //        this.usedSpoolManagerPlugin(updateData.usedSpoolManagerPlugin);
        //        if (updateData.spoolItemData != null){
        //            this.spoolItem = self.spoolDialog.createSpoolItemForTable(updateData.spoolItemData);
        //        } else {
        //            this.spoolItem = null;
        //        }

        //Filament
        if (updateData.filamentModels == null) {
            if (updateData.allFilamentModels != null) {
                updateData.filamentModels = updateData.allFilamentModels;
            }
        }
        if (
            updateData.filamentModels != null &&
            Object.keys(updateData.filamentModels).length != 0
        ) {
            // result from backend
            this.allFilamentModels = updateData.filamentModels;
            this.allToolKeys = Object.keys(this.allFilamentModels);
            this.allToolKeys = this.allToolKeys.sort(); // total must be on the bottom
            this.isMultiToolPrint(Object.keys(this.allFilamentModels).length > 1);
            var totalFilamentModel = updateData.filamentModels["total"]; // should always be present
            // should never happen, but in the past we have some jobs where "total" is missing
            if (totalFilamentModel != null) {
                this.diameter(totalFilamentModel.diameter);
                this.density(totalFilamentModel.density);
                this.material(totalFilamentModel.material);
                this.vendor(totalFilamentModel.vendor);
                this.spoolName(totalFilamentModel.spoolName);
                this.weight(totalFilamentModel.weight);
                //            this.usedLength( formatFilamentLength(updateData.filamentEntity.usedLength) );
                //            this.calculatedLength( formatFilamentLength(updateData.filamentEntity.calculatedLength) );
                this.usedLengthFormatted(totalFilamentModel.usedLengthFormatted);
                this.calculatedLengthFormatted(
                    totalFilamentModel.calculatedLengthFormatted
                );
                this.usedWeight(totalFilamentModel.usedWeight);
                this.usedCost(totalFilamentModel.usedCost);
            }
        }

        this.isCostsAvailable(updateData.isCostsAvailable);
        if (
            this.isCostsAvailable() == true &&
            Object.prototype.hasOwnProperty.call(updateData, "costs")
        ) {
            // data from backend
            this.totalCosts(updateData.costs.totalCosts?.toFixed(2));
            this.filamentCost(updateData.costs.filamentCost?.toFixed(2));
            this.electricityCost(updateData.costs.electricityCost?.toFixed(2));
            this.printerCost(updateData.costs.printerCost?.toFixed(2));
            this.sparePartsCost(updateData.costs.sparePartsCost?.toFixed(2));
            this.otherCostLabel(updateData.costs.otherCostLabel);
            this.otherCost(updateData.costs.otherCost?.toFixed(2));
            this.currencySymbol(updateData.costs.currencySymbol);
            this.withDefaultSpoolValues(updateData.costs.withDefaultSpoolValues);
        } else {
            this.totalCosts(updateData.totalCosts);
            this.filamentCost(updateData.filamentCost);
            this.electricityCost(updateData.electricityCost);
            this.printerCost(updateData.printerCost);
            this.sparePartsCost(updateData.sparePartsCost);
            this.otherCostLabel(updateData.otherCostLabel);
            this.otherCost(updateData.otherCost);
            this.currencySymbol(updateData.currencySymbol);
            this.withDefaultSpoolValues(updateData.withDefaultSpoolValues);
        }

        this.snapshotFilename(updateData.snapshotFilename);
        this.slicerSettingsAsText(updateData.slicerSettingsAsText);
        this.technicalLog(updateData.technicalLog);
        this.maintenanceReport(updateData.maintenanceReport);
        // Both are answered by the edit dialog on its own (the table does not carry them any
        // more), so only overwrite what was fetched if this update actually brings a value.
        if (updateData.isRePrintable !== undefined) {
            this.isRePrintable(updateData.isRePrintable);
        }
        if (updateData.fullFileLocation !== undefined) {
            this.fullFileLocation(updateData.fullFileLocation);
        }
    };

    /**
     * Which columns of the table are shown.
     *
     * @constructor
     */
    var TableAttributeVisibility = function () {
        this.status = ko.observable(true);
        this.user = ko.observable(true);
        this.date = ko.observable(true);
        this.startDateTime = ko.observable(true);
        this.endDateTime = ko.observable(true);
        this.duration = ko.observable(true);
        this.file = ko.observable(true);
        this.fileName = ko.observable(true);
        this.fileSize = ko.observable(true);
        this.tempBed = ko.observable(true);
        this.tempTool = ko.observable(true);
        this.height = ko.observable(true);
        this.layer = ko.observable(true);
        this.usage = ko.observable(true);
        this.material = ko.observable(true);
        this.vendor = ko.observable(true);
        this.spool = ko.observable(true);
        this.usedLength = ko.observable(true);
        this.usedWeight = ko.observable(true);
        this.note = ko.observable(true);
        this.costs = ko.observable(true);
        this.image = ko.observable(true);
    };

    ////////////////////////////////////////////////////////////////////////////// VIEW MODEL
    /**
     * Print job table, dialogs and the plugin's settings page.
     *
     * @constructor
     * @param {Array} parameters - loginStateViewModel, settingsViewModel and accessViewModel.
     */
    function PrintjobhistoryExtendedViewModel(parameters) {
        var PLUGIN_ID = "PrintJobHistoryExtended"; // from setup.py plugin_identifier

        var self = this;

        /// START MOCK MODEL
        var emptyPrintJobItemAsJson = {
            databaseId: null,
            printStartDateTimeFormatted: "",
            printEndDateTimeFormatted: "",
            printStatusResult: "success",
            duration: "",
            durationFormatted: "",
            fileName: "",
            fileSize: "",
            fileSizeFormatted: "",
            temperatureBed: "0.0",
            temperatureNozzle: "0.0",
            printedHeight: "0.0 / 0.0",
            printedLayers: "0 / 0",
            spoolName: "",
            spoolCost: "",
            material: "",
            usedLengthFormatted: "",
            calculatedLengthFormatted: "",
            usedWeight: "",
            usedCost: "",
            noteText: "",
            noteDeltaFormat: null,
            noteHtml: "",
            snapshotFilename: "empty",
            slicerSettingsAsText: "",
            technicalLog: ""
        };
        var printHistoryJobItems = [];

        //         var printHistoryJobItems = [
        //              {
        //                 "databaseId" : ko.observable(1),
        //                 "success" : ko.observable("1"),
        //                 "printStartDateTimeFormatted" : "19.09.2019 16:25",
        //                 "printEndDateTimeFormatted" : "19.09.2019 17:25",
        //                 "printStatusResult" : ko.observable("success"),
        //                 "duration" : "123",
        //                 "durationFormatted" : "1h12min",
        //                 "fileName" : "Legolas.gcode",
        //                 "fileSize" : "134",
        //                 "fileSizeFormatted" : "134KB",
        //                 "temperatureBed" : "50C",
        //                 "temperatureNozzle" : "200C",
        //                 "printedHeight" : "23 / 23mm",
        //                 "printedLayers" : "149 / 149",
        //                 "spoolName" : "myspool",
        //                 "spoolCost" : "2,23",
        //                 "material" : "PLA",
        //                 "usedLengthFormatted" : "1m22mm",
        //                 "calculatedLengthFormatted" : "12,5g",
        //                 "usedWeight" : "12,5g",
        //                 "usedCost" : "0,003",
        //                  "isCostsAvailable": ko.observable(false),
        //                 "noteText" : "Good output of Legolas",
        //                 "noteDeltaFormat" : "Good output of Legolas",
        //                 "noteHtml" : "<h1>Good output of Legolas</h1>",
        //                 "snapshotFilename" : ko.observable("20191003-123322"),
        //                 "slicerSettingsAsText" : ko.observable()
        // //                "usedSpoolManagerPlugin": ko.observable()
        //             },{
        //                 "databaseId" : ko.observable(2),
        //                 "success" : ko.observable("0"),
        //                 "printStartDateTimeFormatted" : "20.09.2019 15:25",
        //                 "printEndDateTimeFormatted" : "20.09.2019 17:25",
        //                 "printStatusResult" : ko.observable("fail"),
        //                 "duration" : "321",
        //                 "durationFormatted" : "2h34min",
        //                 "fileName" : "Benchy3D.gcode",
        //                 "fileSize" : "324",
        //                 "fileSizeFormatted" : "324KB",
        //                 "temperatureBed" : "60C",
        //                 "temperatureNozzle" : "220C",
        //
        //                 "printedHeight" : "13 / 143mm",
        //                 "printedLayers" : "3 / 68",
        //                 "spoolName" : "Master",
        //                 "spoolCost" : "2,23",
        //                 "material" : "ABS",
        //                 "usedLengthFormatted" : "2m22mm",
        //                 "calculatedLengthFormatted" : "312,6g",
        //                 "usedWeight" : "312,6g",
        //                 "usedCost" : "1,34",
        //
        //                 "noteText" : "Bad quality",
        //                 "noteDeltaFormat" : "Bad quality",
        //                 "noteHtml" : "<h2>Bad quality,/h2>",
        //                 "snapshotFilename" : ko.observable("20191003-153312"),
        //                 "slicerSettingsAsText" : ko.observable()
        // //                "usedSpoolManagerPlugin": ko.observable()
        //             }
        //         ];
        //        self.printJobHistoryExtendedListHelper.updateItems(printHistoryJobItems);

        /// END MOCK MODEL

        // assign the injected parameters, e.g.:
        self.loginStateViewModel = parameters[0];
        self.loginState = parameters[0];
        self.settingsViewModel = parameters[1];
        self.accessViewModel = parameters[2];
        self.printerStateViewModel = parameters[3];

        // One place to ask what the current user may do. Every guarded call below goes
        // through these, so a route whose permission changes server-side has a single
        // counterpart here. Without them a read-only user collects a 403 per loader on
        // every page load, in the very tab this permission exists to open up.
        /**
         * Return a permission of the access view model.
         *
         * @param {string} name - Permission name.
         * @returns {Object|undefined} Permission, or undefined if unknown.
         */
        var permissionOf = function (name) {
            return self.accessViewModel != null &&
                self.accessViewModel.permissions != null
                ? self.accessViewModel.permissions[name]
                : undefined;
        };
        /**
         * Check whether the user has a permission; unknown permissions count as denied.
         *
         * @param {string} name - Permission name.
         * @returns {boolean} True if granted.
         */
        var hasPermission = function (name) {
            var permission = permissionOf(name);
            // An unknown permission means the plugin's hook has not been processed yet;
            // treat it as denied rather than firing a request that will 403.
            return (
                permission !== undefined &&
                self.loginState.hasPermission(permission) === true
            );
        };
        /**
         * Mirrors _canViewHistory server-side: OctoPrint has no implication between
         * permissions, so a holder of a write permission would otherwise be refused the
         * table here while the API hands it over.
         *
         * @returns {boolean} Whether the user may see the history.
         */
        self.canView = function () {
            return (
                hasPermission("PLUGIN_PRINTJOBHISTORYEXTENDED_VIEW") ||
                hasPermission("PLUGIN_PRINTJOBHISTORYEXTENDED_EDIT_JOB") ||
                hasPermission("PLUGIN_PRINTJOBHISTORYEXTENDED_DELETE_JOB")
            );
        };
        /**
         * Whether the user may edit print jobs.
         *
         * @returns {boolean} Permission.
         */
        self.canEdit = function () {
            return hasPermission("PLUGIN_PRINTJOBHISTORYEXTENDED_EDIT_JOB");
        };
        /**
         * Whether the user may change OctoPrint's settings.
         *
         * @returns {boolean} Permission.
         */
        self.canChangeSettings = function () {
            return hasPermission("SETTINGS");
        };

        self.pluginSettings = null;

        self.apiClient = new PrintJobHistoryExtendedAPIClient(PLUGIN_ID, BASEURL);
        self.componentFactory = new PrintJobComponentFactory(PLUGIN_ID);
        self.printJobEditDialog = new PrintJobHistoryExtendedEditDialog(null, null);
        self.pluginCheckDialog = new PrintJobHistoryExtendedPluginCheckDialog();
        self.statisticDialog = new StatisticDialog();
        self.compareSlicerSettingsDialog = new CompareSlicerSettingsDialog();
        self.messageConfirmDialog =
            new PrintJobHistoryExtendedPluginMessageConfirmDialog();
        self.legacyMigration = new PrintJobHistoryExtendedLegacyMigration();

        self.printJobForEditing = ko.observable();
        self.printJobForEditing(new PrintJobItem(printHistoryJobItems[0]));

        // SpoolManagerExtended books the filament usage a moment after the job is stored,
        // so the dialog can open before the numbers exist. This drives a small hint above
        // the tabs; without it the zeros look like a result instead of a pending value.
        self.isFilamentUsagePending = ko.observable(false);
        self.filamentUsagePendingJobId = null;
        self.filamentUsagePendingTimeoutId = null;

        /**
         * Never leave the spinner running forever: an older SpoolManagerExtended never
         * sends the usage, and a promise we cannot keep is worse than no hint at all.
         *
         * @param {number} databaseId - Job waiting for its filament usage.
         */
        self.startFilamentUsagePending = function (databaseId) {
            self.stopFilamentUsagePending();
            self.filamentUsagePendingJobId = databaseId;
            self.isFilamentUsagePending(true);
            self.filamentUsagePendingTimeoutId = window.setTimeout(function () {
                self.stopFilamentUsagePending();
            }, 15000);
        };

        /** Stops waiting for the filament usage. */
        self.stopFilamentUsagePending = function () {
            if (self.filamentUsagePendingTimeoutId != null) {
                window.clearTimeout(self.filamentUsagePendingTimeoutId);
                self.filamentUsagePendingTimeoutId = null;
            }
            self.filamentUsagePendingJobId = null;
            self.isFilamentUsagePending(false);
        };

        self.printJobToShowAfterStartup = null;
        self.missingPluginDialogMessage = null;
        self.messageConfirmDialogData = null;

        //self.tableAttributeVisibility = ko.observable();
        self.tableAttributeVisibility = new TableAttributeVisibility();

        self.isPrintHistoryPluginAvailable = ko.observable(false);
        self.isSpoolManagerInstalled = ko.observable(false);
        self.isSpoolManagerInstalledText = ko.observable(gettext("unknown"));
        self.isTasmotaInstalled = ko.observable(false);
        self.isTasmotaInstalledText = ko.observable(gettext("unknown"));
        self.tasmotaPlugs = ko.observableArray([]);
        self.isMaintenanceManagerInstalled = ko.observable(false);
        self.isMaintenanceManagerInstalledText = ko.observable(gettext("unknown"));

        self.databaseFileLocation = ko.observable();
        self.snapshotFileLocation = ko.observable();

        // database backend / external database
        // outcome of the last test or action, shown next to its target: "internal" or
        // "external" for a database, "scheme" for the scheme upgrade
        self.databaseResult = ko.observable({target: "", success: true, text: ""});
        self.databaseBusy = ko.observable(false);
        self.databaseLoading = ko.observable(false);
        self.databaseTestInProgress = ko.observable(false);
        self.databaseSchemeUpgradeInProgress = ko.observable(false);
        // copying to the external database needs a connection test that went well
        self.databaseExternalTested = ko.observable(false);
        // Counts up with every request about the databases and every change of the settings
        // they depend on: an answer to an older one is not shown.
        var databaseRevision = 0;
        // The database settings (as JSON) the numbers of the external database belong to,
        // and those in use, which are in the dialog when it opens.
        var externalNumbersOf = ko.observable("");
        var savedDatabaseSettings = "";
        // "internal" or "external": the database in use, whatever the radio shows
        self.activeDatabase = ko.observable("");
        self.databaseInstanceName = ko.observable("");
        self.databaseSchemeVersionFromPlugin = ko.observable("-");
        self.databaseLocalSchemeVersion = ko.observable("-");
        self.databaseLocalJobCount = ko.observable("-");
        self.databaseLocalError = ko.observable("");
        self.databaseExternalSchemeVersion = ko.observable("-");
        self.databaseExternalJobCount = ko.observable("-");
        // those stored under the name of this instance
        self.databaseExternalOwnJobCount = ko.observable("-");
        self.databaseSchemeUpgradeNeeded = ko.observable(false);
        self.knownInstanceNames = ko.observableArray([]);

        self.currencySymbol = ko.observable();
        self.currencyFormat = ko.observable();

        self.csvImportDialog = new PrintJobHistoryExtendedImportDialog();

        ////////////////////////////////////////////////////// Knockout model-binding/observer

        ///////////////////////////////////////////////////// START: HELPER
        /** Load the table settings stored in the browser. */
        var loadSettingsFromBrowserStore = function () {
            initTableVisibilities();

            // TODO maybe in a separate js-file
            // load all settings from browser storage
            if (!Modernizr.localstorage) {
                // damn!!!
                return false;
            }
            // "pjhe.", not "pjh.": the original PrintJobHistory uses "pjh." on the same origin
            var storageKey = "pjhe.table.selectedPageSize";
            if (localStorage[storageKey] == null) {
                localStorage[storageKey] = "25"; // default page size
            } else {
                self.printJobHistoryExtendedTableHelper.selectedPageSize(
                    localStorage[storageKey]
                );
            }
            self.printJobHistoryExtendedTableHelper.selectedPageSize.subscribe(
                function (newValue) {
                    localStorage[storageKey] = newValue;
                }
            );
        };

        /**
         * Shows a notification, unless the same one is still open.
         *
         * @param {string} popupType - PNotify type.
         * @param {string} popupTitle - Title.
         * @param {string} message - Text.
         * @param {boolean} [hide=false] - Hide it after a while.
         */
        self.showPopUp = function (popupType, popupTitle, message, hide) {
            var options = printJobHistoryExtendedPopUpOptions(
                popupType,
                popupTitle,
                message,
                hide
            );
            if ($("." + options.addclass).length < 1) {
                new PNotify(options);
            }
        };

        ///////////////////////////////////////////////////// END: HELPER

        ///////////////////////////////////////////////////// START: SETTINGS
        self.busyIndicatorActive = ko.observable(false);

        self.downloadDatabaseUrl = ko.observable();

        // The webcam OctoPrint takes snapshots with ("Webcam & Timelapse"). Same lookup as
        // OctoPrint's own timelapse view model; the old snapshot URL setting is only a
        // deprecated view of the default webcam.
        self.snapshotWebcam = ko.pureComputed(function () {
            var snapshotWebcamName = self.settingsViewModel.webcam_snapshotWebcam();
            return self.settingsViewModel.webcam_webcams().find(function (webcam) {
                return webcam.name == snapshotWebcamName;
            });
        });
        self.canTakeWebcamSnapshot = ko.pureComputed(function () {
            var webcam = self.snapshotWebcam();
            return webcam != null && webcam.canSnapshot == true;
        });
        self.snapshotWebcamDisplayName = ko.pureComputed(function () {
            var webcam = self.snapshotWebcam();
            return webcam != null ? webcam.displayName : "";
        });

        /**
         * Shows the outcome of a database action next to what it is about.
         *
         * @param {string} target - `internal`, `external` or `scheme`.
         * @param {boolean} success - Green when true, else red.
         * @param {string} text - Text; empty clears the last one.
         */
        self.showDatabaseResult = function (target, success, text) {
            self.databaseResult({target: target, success: success, text: text});
        };

        /** Clears what is known of the database described in the dialog. */
        self.forgetDatabaseResult = function () {
            databaseRevision += 1;
            self.databaseExternalTested(false);
            self.showDatabaseResult("", true, "");
        };

        /**
         * Deletes the print jobs in a database after asking.
         *
         * @param {string} databaseType - `internal` empties the local database, `external`
         *     deletes the print jobs of this instance and those without an instance name.
         */
        self.deleteDatabaseAction = function (databaseType) {
            var message = gettext(
                "All print jobs in the local database will be deleted. This cannot be undone."
            );
            if (databaseType == "external") {
                message = _.sprintf(
                    gettext(
                        "All print jobs of %(instance)s in the external database %(database)s will be deleted, also those of another OctoPrint with the same name and those without an instance name. Print jobs of other names are kept. This cannot be undone."
                    ),
                    {
                        instance: "<b>" + _.escape(self.databaseInstanceName()) + "</b>",
                        database:
                            "<b>" + _.escape(self.pluginSettings.databaseName()) + "</b>"
                    }
                );
            }
            showConfirmationDialog({
                title: gettext("Delete print jobs"),
                message: message,
                question: gettext("Do you really want to delete them?"),
                cancel: gettext("Keep print jobs"),
                proceed: gettext("Delete print jobs"),
                proceedClass: "danger",
                nofade: true,
                onproceed: function () {
                    deleteDatabase(databaseType);
                }
            });
        };

        /**
         * Deletes the print jobs in a database and shows the outcome.
         *
         * @param {string} databaseType - `internal` or `external`.
         */
        var deleteDatabase = function (databaseType) {
            self.databaseBusy(true);
            self.showDatabaseResult(databaseType, true, "");
            self.apiClient.callDeleteDatabase(
                databaseType,
                self.buildDatabaseSettings(),
                function (responseData) {
                    self.databaseBusy(false);
                    var metaData = responseData.metadata;
                    var message = _.sprintf(
                        ngettext(
                            "Deleted %(count)s print job.",
                            "Deleted %(count)s print jobs.",
                            metaData.deletedJobCount
                        ),
                        {count: metaData.deletedJobCount}
                    );
                    if (metaData.success != true) {
                        message = _.sprintf(gettext("Deleting failed: %(error)s"), {
                            error: metaData.errorMessage
                        });
                    }
                    self.showDatabaseResult(
                        databaseType,
                        metaData.success == true,
                        message
                    );
                    self.printJobHistoryExtendedTableHelper.reloadItems();
                    self.refreshDatabaseMetaData();
                    self.loadKnownInstances();
                },
                function () {
                    self.databaseBusy(false);
                    self.showDatabaseResult(
                        databaseType,
                        false,
                        gettext("Deleting failed. See octoprint.log for details.")
                    );
                }
            );
        };

        /**
         * Collect the database settings from the dialog, so they can be tested before saving.
         *
         * @returns {Object} Database settings from the dialog.
         */
        self.buildDatabaseSettings = function () {
            return {
                useExternal: self.pluginSettings.useExternal(),
                databaseType: self.pluginSettings.databaseType(),
                databaseHost: self.pluginSettings.databaseHost(),
                databasePort: self.pluginSettings.databasePort(),
                databaseName: self.pluginSettings.databaseName(),
                databaseUser: self.pluginSettings.databaseUser(),
                databasePassword: self.pluginSettings.databasePassword()
            };
        };

        /**
         * Shows scheme versions and job counts of the databases.
         *
         * @param {Object} metaData - Answer of the database routes.
         * @param {number} revision - `databaseRevision` when it was asked for.
         * @param {string} settings - The database settings it was asked for, as JSON.
         * @returns {boolean} Whether it still is about the database in the dialog.
         */
        self.handleDatabaseMetaDataResponse = function (metaData, revision, settings) {
            // a failed connection test has no numbers, those of the local file still stand
            if (metaData.schemeVersionFromPlugin != null) {
                self.activeDatabase(metaData.activeDatabase);
                self.databaseInstanceName(metaData.instanceName);
                self.databaseSchemeVersionFromPlugin(metaData.schemeVersionFromPlugin);
                self.databaseLocalSchemeVersion(
                    metaData.localSchemeVersion == null
                        ? "-"
                        : metaData.localSchemeVersion
                );
                self.databaseLocalJobCount(
                    metaData.localJobCount == null ? "-" : metaData.localJobCount
                );
                self.databaseLocalError(metaData.localErrorMessage || "");
                self.databaseSchemeUpgradeNeeded(metaData.schemeUpgradeNeeded == true);
            }
            if (revision != databaseRevision) {
                return false;
            }
            self.databaseExternalSchemeVersion(
                metaData.externalSchemeVersion == null
                    ? "-"
                    : metaData.externalSchemeVersion
            );
            self.databaseExternalJobCount(
                metaData.externalJobCount == null ? "-" : metaData.externalJobCount
            );
            self.databaseExternalOwnJobCount(
                metaData.externalOwnJobCount == null ? "-" : metaData.externalOwnJobCount
            );
            externalNumbersOf(settings);
            return true;
        };

        /**
         * Shows why a database could not be reached.
         *
         * @param {string} target - `internal` or `external`.
         * @param {string} errorMessage - Reason from the server.
         */
        var showConnectionError = function (target, errorMessage) {
            self.showDatabaseResult(
                target,
                false,
                printJobHistoryExtendedConnectionError(errorMessage)
            );
        };

        /** The database selected in the dialog: `internal` or `external`. */
        var selectedDatabase = function () {
            return self.pluginSettings.useExternal() == true ? "external" : "internal";
        };

        /** Refreshes scheme versions and job counts of the databases in use. */
        self.loadDatabaseMetaData = function () {
            databaseRevision += 1;
            var revision = databaseRevision;
            self.databaseLoading(true);
            self.apiClient.callLoadDatabaseMetaData(
                function (responseData) {
                    self.databaseLoading(false);
                    var metaData = responseData.metadata;
                    var isCurrent = self.handleDatabaseMetaDataResponse(
                        metaData,
                        revision,
                        savedDatabaseSettings
                    );
                    // No success message, nobody asked for it. A failure explains the
                    // missing numbers.
                    if (isCurrent && metaData.success != true) {
                        showConnectionError(selectedDatabase(), metaData.errorMessage);
                    }
                },
                function () {
                    self.databaseLoading(false);
                }
            );
        };

        /** Refreshes scheme versions and job counts of the databases in the dialog. */
        self.refreshDatabaseMetaData = function () {
            databaseRevision += 1;
            var revision = databaseRevision;
            var databaseSettings = self.buildDatabaseSettings();
            self.apiClient.callTestDatabaseConnection(
                databaseSettings,
                function (responseData) {
                    self.handleDatabaseMetaDataResponse(
                        responseData.metadata,
                        revision,
                        ko.toJSON(databaseSettings)
                    );
                }
            );
        };

        /** Tests the connection to the database selected in the dialog. */
        self.testDatabaseConnection = function () {
            var target = selectedDatabase();
            self.databaseBusy(true);
            self.databaseTestInProgress(true);
            self.forgetDatabaseResult();
            var revision = databaseRevision;
            var databaseSettings = self.buildDatabaseSettings();

            /** Give the buttons back. */
            var finish = function () {
                self.databaseBusy(false);
                self.databaseTestInProgress(false);
            };

            self.apiClient.callTestDatabaseConnection(
                databaseSettings,
                function (responseData) {
                    finish();
                    var metaData = responseData.metadata;
                    var isCurrent = self.handleDatabaseMetaDataResponse(
                        metaData,
                        revision,
                        ko.toJSON(databaseSettings)
                    );
                    if (!isCurrent) {
                        return;
                    }
                    if (metaData.success == true) {
                        self.databaseExternalTested(target == "external");
                        self.showDatabaseResult(
                            target,
                            true,
                            gettext("Database connection successful")
                        );
                    } else {
                        showConnectionError(target, metaData.errorMessage);
                    }
                },
                function () {
                    finish();
                    if (revision == databaseRevision) {
                        self.showDatabaseResult(
                            target,
                            false,
                            gettext(
                                "Connection test failed. See octoprint.log for details."
                            )
                        );
                    }
                }
            );
        };

        // Why the local print jobs cannot be copied into the database in the dialog. Print
        // jobs of this instance in it are a reason without a connection test as well.
        self.copyProblem = ko.pureComputed(function () {
            var settings = ko.toJSON(self.buildDatabaseSettings());
            var ownExternalJobs =
                externalNumbersOf() == settings
                    ? Number(self.databaseExternalOwnJobCount())
                    : 0;
            if (
                self.pluginSettings.useExternal() != true ||
                !(self.databaseExternalTested() || ownExternalJobs > 0)
            ) {
                return "";
            }
            return printJobHistoryExtendedCopyProblem({
                localError: self.databaseLocalError(),
                localJobs: self.databaseLocalJobCount(),
                localScheme: self.databaseLocalSchemeVersion(),
                pluginScheme: self.databaseSchemeVersionFromPlugin(),
                externalScheme: self.databaseExternalSchemeVersion(),
                ownExternalJobs: ownExternalJobs,
                instanceName: self.databaseInstanceName(),
                externalInUse:
                    self.activeDatabase() == "external" &&
                    settings == savedDatabaseSettings
            });
        });

        /** Opens the dialog to copy the local database to the external one. */
        self.copyDatabaseAction = function () {
            $("#dialog_printJobHistoryExtended_copyDatabase").modal("show");
        };

        /** Closes the copy dialog. */
        self.cancelCopyDatabaseAction = function () {
            $("#dialog_printJobHistoryExtended_copyDatabase").modal("hide");
        };

        /** Copies the local database to the external one. */
        self.confirmCopyDatabaseAction = function () {
            self.databaseBusy(true);
            self.showDatabaseResult("external", true, "");
            self.apiClient.callCopyDatabase(
                self.buildDatabaseSettings(),
                function (responseData) {
                    self.databaseBusy(false);
                    $("#dialog_printJobHistoryExtended_copyDatabase").modal("hide");
                    var metaData = responseData.metadata;
                    if (metaData.success == true) {
                        var message = _.sprintf(
                            ngettext(
                                "Copied %(count)s print job.",
                                "Copied %(count)s print jobs.",
                                metaData.copiedJobCount
                            ),
                            {count: metaData.copiedJobCount}
                        );
                        if (metaData.skippedJobCount > 0) {
                            message =
                                message +
                                " " +
                                _.sprintf(
                                    ngettext(
                                        "%(count)s print job was already there.",
                                        "%(count)s print jobs were already there.",
                                        metaData.skippedJobCount
                                    ),
                                    {count: metaData.skippedJobCount}
                                );
                        }
                        if (metaData.totalJobCountAfterCopy != null) {
                            message =
                                message +
                                " " +
                                _.sprintf(
                                    ngettext(
                                        "The external database now holds %(count)s print job in total.",
                                        "The external database now holds %(count)s print jobs in total.",
                                        metaData.totalJobCountAfterCopy
                                    ),
                                    {count: metaData.totalJobCountAfterCopy}
                                );
                        }
                        self.showDatabaseResult("external", true, message);
                        self.refreshDatabaseMetaData();
                        self.loadKnownInstances();
                    } else {
                        self.showDatabaseResult(
                            "external",
                            false,
                            _.sprintf(gettext("Copying failed: %(error)s"), {
                                error: metaData.errorMessage
                            })
                        );
                    }
                },
                function () {
                    self.databaseBusy(false);
                    $("#dialog_printJobHistoryExtended_copyDatabase").modal("hide");
                    self.showDatabaseResult(
                        "external",
                        false,
                        gettext("Copying failed. See octoprint.log for details.")
                    );
                }
            );
        };

        /**
         * Downloads a file under the name the server gives it; rejects without a file.
         *
         * @param {string} url - URL of the file.
         * @returns {Promise} Settled when the browser has the file.
         */
        var downloadFile = function (url) {
            return PrintJobHistoryExtendedTransfer.download(url, {gettext: gettext});
        };

        /** Downloads a dump of the external database, or shows why that failed. */
        self.downloadDatabaseDumpAction = function () {
            self.showDatabaseResult("external", true, "");
            self.databaseBusy(true);
            downloadFile(self.apiClient.getDatabaseDumpExportUrl())
                .catch(function (error) {
                    self.showDatabaseResult("external", false, error.message);
                })
                .then(function () {
                    self.databaseBusy(false);
                });
        };

        /**
         * A scheme upgrade rewrites the database in place, so the backup is downloaded FIRST and
         * the migration only starts once it is safely on disk.
         */
        var upgradeDatabaseScheme = function () {
            self.databaseBusy(true);
            self.databaseSchemeUpgradeInProgress(true);
            self.showDatabaseResult("scheme", true, "");

            /** Give the buttons back. */
            var finish = function () {
                self.databaseBusy(false);
                self.databaseSchemeUpgradeInProgress(false);
            };

            /**
             * Show the result of a database schema upgrade.
             *
             * @param {Object} responseData - Server response.
             */
            var handleUpgradeResponse = function (responseData) {
                finish();
                var metaData = responseData.metadata;
                if (metaData.success == true) {
                    self.showDatabaseResult(
                        "scheme",
                        true,
                        _.sprintf(
                            gettext(
                                "Database scheme upgraded to version %(version)s. The backup was downloaded."
                            ),
                            {version: metaData.schemeVersion}
                        )
                    );
                    self.databaseSchemeUpgradeNeeded(false);
                    self.loadDatabaseMetaData();
                } else {
                    self.showDatabaseResult(
                        "scheme",
                        false,
                        _.sprintf(gettext("Scheme upgrade failed: %(error)s"), {
                            error: metaData.errorMessage
                        })
                    );
                }
            };

            /** Show that the database schema upgrade failed. */
            var handleUpgradeFailure = function () {
                finish();
                self.showDatabaseResult(
                    "scheme",
                    false,
                    gettext("Scheme upgrade failed. See octoprint.log for details.")
                );
            };

            /**
             * Stop the upgrade because the backup failed.
             *
             * @param {string} error - Error text.
             */
            var abortWithBackupError = function (error) {
                finish();
                self.showDatabaseResult(
                    "scheme",
                    false,
                    _.sprintf(
                        gettext(
                            "Backup before upgrade failed, upgrade aborted: %(error)s"
                        ),
                        {error: error != null && error.message ? error.message : error}
                    )
                );
            };

            if (self.pluginSettings.useExternal() == true) {
                downloadFile(self.apiClient.getDatabaseDumpExportUrl("upgrade"))
                    .then(function () {
                        self.apiClient.callUpgradeDatabaseScheme(
                            handleUpgradeResponse,
                            handleUpgradeFailure
                        );
                    })
                    .catch(abortWithBackupError);
                return;
            }

            self.apiClient.callCreateDatabaseBackup(
                function (backupResponse) {
                    if (backupResponse == null || backupResponse.success != true) {
                        abortWithBackupError(
                            new Error(
                                backupResponse != null && backupResponse.errorMessage
                                    ? backupResponse.errorMessage
                                    : gettext("Could not create the database backup.")
                            )
                        );
                        return;
                    }
                    var backupFileName = backupResponse.backupFileName;
                    downloadFile(
                        self.apiClient.getDatabaseBackupDownloadUrl(
                            backupFileName,
                            "upgrade"
                        )
                    )
                        .then(function () {
                            self.apiClient.callUpgradeDatabaseScheme(
                                handleUpgradeResponse,
                                handleUpgradeFailure
                            );
                        })
                        .catch(abortWithBackupError);
                },
                function () {
                    abortWithBackupError(
                        new Error(gettext("Could not create the database backup."))
                    );
                }
            );
        };

        /** Upgrades the scheme of the external database after asking. */
        self.upgradeDatabaseSchemeAction = function () {
            showConfirmationDialog({
                title: gettext("Upgrade database scheme"),
                message: gettext(
                    "This changes the external database for every OctoPrint that shares it. An SQL dump is downloaded first; if that fails, the upgrade does not start."
                ),
                question: gettext("Do you really want to upgrade it?"),
                cancel: gettext("Cancel"),
                proceed: gettext("Download backup and upgrade"),
                proceedClass: "warning",
                nofade: true,
                onproceed: function () {
                    upgradeDatabaseScheme();
                }
            });
        };

        /** Loads the instance names for the instance filter. */
        self.loadKnownInstances = function () {
            self.apiClient.callLoadKnownInstances(
                function (responseData) {
                    self.knownInstanceNames(responseData.instanceNames);
                    initInstanceFilter(responseData.currentInstanceName);
                },
                function () {
                    // without the list there is nothing to choose from, the table must still load
                    initInstanceFilter("");
                }
            );
        };

        // The instance filter starts on the instance the user has open and keeps the user's choice,
        // "all" included, in this browser. Only the first call acts: a later reload of the list
        // (after copying to an external database) must not change what the user is looking at.
        var instanceFilterInitialised = false;

        /**
         * Fill the instance filter once, preselecting the current instance.
         *
         * @param {string} currentInstanceName - Name of this instance.
         */
        function initInstanceFilter(currentInstanceName) {
            if (instanceFilterInitialised) {
                return;
            }
            instanceFilterInitialised = true;

            var tableHelper = self.printJobHistoryExtendedTableHelper;
            var instanceNames = self.knownInstanceNames();
            // The OctoPrint instances behind one reverse proxy share an origin and so their
            // localStorage, hence the key carries the instance name.
            var storageKey = "pjhe.table.instanceFilter." + currentInstanceName;

            var selectedInstanceName = "all";
            // With a single instance the filter row is hidden and cannot be changed. Filtering
            // there would hide jobs stored without an instance name for good.
            if (instanceNames.length > 1) {
                var storedInstanceName = null;
                try {
                    storedInstanceName = localStorage.getItem(storageKey);
                } catch (e) {
                    // storage blocked, the default applies
                }
                if (
                    storedInstanceName == "all" ||
                    instanceNames.indexOf(storedInstanceName) >= 0
                ) {
                    selectedInstanceName = storedInstanceName;
                } else if (instanceNames.indexOf(currentInstanceName) >= 0) {
                    selectedInstanceName = currentInstanceName;
                }
            }
            tableHelper.selectedInstanceName(selectedInstanceName);

            // subscribe after the start value is set: only the user's own choice is stored
            tableHelper.selectedInstanceName.subscribe(function (newInstanceName) {
                try {
                    localStorage.setItem(storageKey, newInstanceName);
                } catch (e) {
                    // storage blocked, the choice is just not kept
                }
            });

            tableHelper.releaseLoad();
        }

        // - Export / Import tab. It works on the database in use, whatever the Storage tab
        //   shows, so it asks the server which one that is.
        self.transferDatabase = ko.observable("");
        // What the tab offers to download.
        self.transferUrls = {
            csv: function () {
                return self.apiClient.getExportUrl("CSV");
            },
            example: function () {
                return self.apiClient.getSampleCSVUrl();
            },
            database: function () {
                return self.apiClient.getDownloadDatabaseUrl();
            },
            dump: function () {
                return self.apiClient.getDatabaseDumpExportUrl();
            },
            legacy: function () {
                return self.apiClient.getExportUrl("legacyPrintHistory");
            }
        };
        self.transferJobCount = ko.observable("?");
        self.transferInstanceName = ko.observable("");

        /** Asks for the database in use and the number of its print jobs. */
        self.reloadTransferDatabase = function () {
            self.apiClient.callLoadDatabaseMetaData(function (responseData) {
                var metaData = responseData.metadata;
                var isExternal = metaData.activeDatabase == "external";
                self.transferDatabase(isExternal ? "mysql" : "local");
                // A replace leaves those of other printers alone.
                var count = isExternal
                    ? metaData.externalReplaceJobCount
                    : metaData.localJobCount;
                self.transferJobCount(count == null ? "?" : count);
                self.transferInstanceName(metaData.instanceName);
            });
        };

        /**
         * Asks before print jobs are replaced.
         *
         * @param {File} file - The file to import.
         * @returns {Promise<boolean>} Whether to go on.
         */
        var confirmReplacePrintJobs = function (file) {
            var message =
                self.transferDatabase() == "local"
                    ? gettext(
                          "All %(count)s print job(s) are deleted and replaced by those in %(file)s. A backup is downloaded first."
                      )
                    : gettext(
                          "All %(count)s print job(s) of %(instance)s are deleted and replaced by those of this printer in %(file)s. Print jobs of other printers stay as they are. A backup is downloaded first."
                      );
            return new Promise(function (resolve) {
                showConfirmationDialog({
                    title: gettext("Replace print jobs"),
                    message: _.sprintf(message, {
                        count: self.transferJobCount(),
                        instance: "<b>" + _.escape(self.transferInstanceName()) + "</b>",
                        file: _.escape(file.name)
                    }),
                    question: gettext("Do you really want to replace them?"),
                    cancel: gettext("Keep print jobs"),
                    proceed: gettext("Replace print jobs"),
                    proceedClass: "danger",
                    nofade: true,
                    onproceed: function () {
                        resolve(true);
                    },
                    onclose: function () {
                        resolve(false);
                    }
                });
            });
        };

        /** Shows the print jobs and numbers after an import. */
        var reloadAfterImport = function () {
            self.printJobHistoryExtendedTableHelper.reloadItems();
            self.loadKnownInstances();
            self.reloadTransferDatabase();
        };

        /**
         * Sends a `.db` file or a dump and tells what came of it.
         *
         * @param {Promise<Object>} answered - The answer of the import route.
         * @param {string} mode - `append` or `replace`.
         * @returns {Promise<string>} The result.
         */
        var importedPrintJobs = function (answered, mode) {
            return answered.then(function (answer) {
                if (answer.success != true) {
                    throw new Error(answer.errorMessage || gettext("The import failed."));
                }
                reloadAfterImport();
                return self.csvImportDialog.resultText(answer, mode);
            });
        };

        self.transfer = PrintJobHistoryExtendedTransfer.create(ko, {
            gettext: gettext,
            database: self.transferDatabase,
            printing: function () {
                return self.printerStateViewModel.isBusy();
            },
            backup: function () {
                return self.apiClient.callCreateImportBackup().then(function (answer) {
                    return [answer.mandatoryBackupFile]
                        .concat(answer.optionalBackupFiles)
                        .map(function (fileName, index) {
                            return {
                                url: self.apiClient.getDatabaseBackupDownloadUrl(
                                    fileName,
                                    "import"
                                ),
                                optional: index > 0
                            };
                        });
                });
            },
            imports: {
                csv: {
                    confirm: confirmReplacePrintJobs,
                    send: function (file, mode) {
                        // The dialog follows the import, the answer only says it started.
                        self.csvImportDialog.showDialog(function (shouldTableReload) {
                            if (shouldTableReload == true) {
                                reloadAfterImport();
                            }
                        });
                        return self.apiClient.callImportCSV(file, mode).then(
                            function () {
                                return "";
                            },
                            function (error) {
                                self.csvImportDialog.closeDialog();
                                throw error;
                            }
                        );
                    }
                },
                database: {
                    confirm: confirmReplacePrintJobs,
                    send: function (file, mode) {
                        return importedPrintJobs(
                            self.apiClient.callImportDatabaseFile(file, mode),
                            mode
                        );
                    }
                },
                dump: {
                    confirm: confirmReplacePrintJobs,
                    send: function (file, mode) {
                        return importedPrintJobs(
                            self.apiClient.callImportDatabaseDump(file, mode),
                            mode
                        );
                    }
                }
            }
        });

        /////// Report - Template handling
        /**
         * Resets a report template to the default after asking.
         *
         * @param {string} reportType - `single` or `multi`.
         */
        self.resetPrintJobReportTemplate = function (reportType) {
            var result = confirm(
                gettext("Do you really want to reset the report template to the default?")
            );
            if (result == true) {
                self.apiClient.callResetPrintJobReportTemplate(
                    reportType,
                    function (responseData) {
                        // handle response
                        if (responseData.result == true) {
                            if (reportType == "multi") {
                                self.pluginSettings.multiPrintJobTemplateName(
                                    responseData.printJobTemplateName
                                );
                            } else {
                                self.pluginSettings.singlePrintJobTemplateName(
                                    responseData.printJobTemplateName
                                );
                            }
                        }
                    }
                );
            }
        };

        /**
         * URL to download a report template.
         *
         * @param {string} reportType - `single` or `multi`.
         * @returns {string} URL.
         */
        self.downloadPrintJobReportTemplateUrl = function (reportType) {
            return self.apiClient.getPrintJobReportTemplateUrl(reportType);
        };

        self.singlePrintJobReportTemplateUploadName = ko.observable();
        self.multiPrintJobReportTemplateUploadName = ko.observable();
        self.singlePrintJobReportTemplateInProgress = ko.observable(false);
        self.multiPrintJobReportTemplateInProgress = ko.observable(false);

        self.singlePrintJobReportTemplateUploadButton = $(
            "#settings-pjhe-uploadSingleReportTemplate-upload"
        );
        self.multiPrintJobReportTemplateUploadButton = $(
            "#settings-pjhe-uploadMultiReportTemplate-upload"
        );
        self.singlePrintJobReportTemplateUploadData = undefined;
        self.multiPrintJobReportTemplateUploadData = undefined;
        self.singlePrintJobReportTemplateUploadButton.fileupload({
            dataType: "json",
            maxNumberOfFiles: 1,
            autoUpload: false,
            headers: OctoPrint.getRequestHeaders(),
            add: function (e, data) {
                if (data.files.length === 0) {
                    // no files? ignore
                    return false;
                }
                self.singlePrintJobReportTemplateUploadName(data.files[0].name);
                self.singlePrintJobReportTemplateUploadData = data;
            },
            done: function (e, data) {
                self.singlePrintJobReportTemplateInProgress(false);
                self.singlePrintJobReportTemplateUploadName(undefined);
                self.singlePrintJobReportTemplateUploadNameUploadData = undefined;

                if (data.result.result == true) {
                    self.pluginSettings.singlePrintJobTemplateName(
                        data.result.printJobTemplateName
                    );
                }
            },
            error: function () {
                self.singlePrintJobReportTemplateInProgress(false);
            }
        });
        self.multiPrintJobReportTemplateUploadButton.fileupload({
            dataType: "json",
            maxNumberOfFiles: 1,
            autoUpload: false,
            headers: OctoPrint.getRequestHeaders(),
            add: function (e, data) {
                if (data.files.length === 0) {
                    // no files? ignore
                    return false;
                }
                self.multiPrintJobReportTemplateUploadName(data.files[0].name);
                self.multiPrintJobReportTemplateUploadData = data;
            },
            done: function (e, data) {
                self.multiPrintJobReportTemplateInProgress(false);
                self.multiPrintJobReportTemplateUploadName(undefined);
                self.multiPrintJobReportTemplateUploadNameUploadData = undefined;

                if (data.result.result == true) {
                    self.pluginSettings.multiPrintJobTemplateName(
                        data.result.printJobTemplateName
                    );
                }
            },
            error: function () {
                self.multiPrintJobReportTemplateInProgress(false);
            }
        });

        /** Uploads the chosen single job report template. */
        self.performSinglePrintJobReportTemplateUploadNameFromUpload = function () {
            if (self.singlePrintJobReportTemplateUploadData === undefined) return;

            self.singlePrintJobReportTemplateInProgress(true);

            self.singlePrintJobReportTemplateUploadData.submit();
        };
        /** Uploads the chosen multi job report template. */
        self.performMultiPrintJobReportTemplateUploadNameFromUpload = function () {
            if (self.multiPrintJobReportTemplateUploadData === undefined) return;

            self.multiPrintJobReportTemplateInProgress(true);

            self.multiPrintJobReportTemplateUploadData.submit();
        };

        /**
         * Opens a report rendered with sample data.
         *
         * @param {string} reportType - `single` or `multi`.
         */
        self.reportSamplePrintJobItem = function (reportType) {
            if (reportType == "multi") {
                window
                    .open(self.apiClient.callCreateMultiReportUrl("sample"), "_blank")
                    .focus();
            } else {
                window
                    .open(self.apiClient.callCreateSingleReportUrl("sample"), "_blank")
                    .focus();
            }
        };
        /**
         * URL of the report of all shown jobs or of the selected ones.
         *
         * @param {string} [reportAll] - `all` for every shown job.
         * @returns {string} URL.
         */
        self.reportMultiPrintJobItem = function (reportAll) {
            var tableQuery = null;
            if ("all" == reportAll) {
                tableQuery = self.printJobHistoryExtendedTableHelper.getTableQuery();
            } else {
                var selectedTableItems =
                    self.printJobHistoryExtendedTableHelper.selectedTableItems();
                if (selectedTableItems.length > 0) {
                    tableQuery = "databaseIds=" + self.selectedDatabaseIdsAsCSV;
                } else {
                    tableQuery = self.printJobHistoryExtendedTableHelper.getTableQuery();
                }
            }
            return self.apiClient.callCreateMultiReportUrl(tableQuery);
        };

        ///////////////////////////////////////////////////// END: SETTINGS

        ///////////////////////////////////////////////////// START: OctoPrint Hooks

        /** Takes the plugin settings, initializes the dialogs and the settings reset button. */
        self.onBeforeBinding = function () {
            // assign current pluginSettings
            self.pluginSettings = self.settingsViewModel.settings.plugins[PLUGIN_ID];
            // a connection test only counts for the settings it was made with
            ko.computed(function () {
                return ko.toJSON(self.buildDatabaseSettings());
            }).subscribe(self.forgetDatabaseResult);
            // the view model, not settings.webcam: that is still undefined here when the
            // first settings response has not arrived yet.
            // loginState is needed because /api/util/test demands a recent password entry.
            self.printJobEditDialog.init(
                self.apiClient,
                self.settingsViewModel,
                self.loginState,
                self.canEdit
            );
            self.pluginCheckDialog.init(self.apiClient, self.pluginSettings);
            self.messageConfirmDialog.init(self.apiClient, self.pluginSettings);
            self.csvImportDialog.init(self.apiClient);
            self.statisticDialog.init(self.apiClient);
            self.compareSlicerSettingsDialog.init(
                self.apiClient,
                self.busyIndicatorActive
            );
            self.legacyMigration.init(PLUGIN_ID);
            // its status is loaded from loadWhatThisUserMaySee, once the permissions are known

            // load browser stored settings
            loadSettingsFromBrowserStore();

            // resetSettings-Stuff
            new PrintJobHistoryExtendedResetSettingsUtilV3(
                self.pluginSettings
            ).assignResetSettingsFeature(PLUGIN_ID, function () {
                // no additional reset function
            });
        };

        // loginState.userneeds is filled from an asynchronous response, and hasPermission
        // answers false while it is still undefined. Binding therefore runs before the
        // permissions are known, so everything permission-dependent is loaded from here and
        // this runs again once they arrive - otherwise the first, premature answer would
        // stand and the table would stay empty even for an admin.
        /** Load the data the user's permissions allow. */
        var loadWhatThisUserMaySee = function () {
            if (self.canChangeSettings()) {
                self.downloadDatabaseUrl(self.apiClient.getDownloadDatabaseUrl());
                self.legacyMigration.loadStatus();
            }
            if (self.canView()) {
                // loadKnownInstances resolves the instance filter and releases the table's
                // held initial load in its callback, so it is what starts the table. Calling
                // reloadItems here instead would hit the hold and do nothing.
                self.loadKnownInstances();
            }
        };

        /**
         * OctoPrint calls this whenever the current user's needs change, which includes the
         * moment they first arrive. The core view models (files, connection) hook it for the
         * same reason.
         */
        self.onUserPermissionsChanged = function () {
            loadWhatThisUserMaySee();
        };

        /** Starts the Storage tab afresh: current numbers, no old messages. */
        self.onSettingsShown = function () {
            self.forgetDatabaseResult();
            savedDatabaseSettings = ko.toJSON(self.buildDatabaseSettings());
            // the name whose print jobs get deleted, it may have been changed and saved
            self.databaseInstanceName("");
            self.loadDatabaseMetaData();
            self.transfer.reset();
            self.reloadTransferDatabase();
        };

        /** Loads what the user may see and opens dialogs that waited for the binding. */
        self.onAfterBinding = function () {
            // all inits were done
            loadWhatThisUserMaySee();

            // the Storage tab may have changed the number of print jobs meanwhile
            $('a[href="#tab-pjhe-Export-Import"]').on(
                "shown",
                self.reloadTransferDatabase
            );

            // the calendar only loads while its sub-tab is on screen
            $('#pjhe_tabs a[data-toggle="tab"]').on("shown", function (event) {
                if ($(event.target).attr("href") == "#pjhe_tab_calendar") {
                    self.calendar.shown();
                } else {
                    self.calendar.hidden();
                }
            });

            // to bring up dialogs the binding must be already done
            if (self.printJobToShowAfterStartup != null) {
                self.showPrintJobDetailsDialogAction(
                    self.printJobToShowAfterStartup,
                    true
                );
            }
            if (self.missingPluginDialogMessage != null) {
                self.pluginCheckDialog.showMissingPluginsDialog(
                    self.missingPluginDialogMessage
                );
                self.missingPluginDialogMessage = null;
            }
            if (self.messageConfirmDialogData != null) {
                self.messageConfirmDialog.showDialog(self.messageConfirmDialogData);
                self.messageConfirmDialogData = null;
            }
        };

        /**
         * Remembers the user for new jobs.
         *
         * @param {Object} currentUser - Logged-in user.
         */
        self.onUserLoggedIn = function (currentUser) {
            self.printJobEditDialog.setCurrentUser(currentUser);
            loadWhatThisUserMaySee();
        };

        /** Clears the table. */
        self.onUserLoggedOut = function () {
            if (self.printJobEditDialog != null) {
                self.printJobEditDialog.setCurrentUser(null);
            }
        };

        /**
         * Handles the plugin messages: table reloads, edit dialog, filament usage, import status,
         * optional plugins and pop-ups.
         *
         * @param {string} plugin - Plugin identifier.
         * @param {Object} data - Message with its `action`.
         */
        self.onDataUpdaterPluginMessage = function (plugin, data) {
            if (plugin != PLUGIN_ID) {
                return;
            }

            if ("initalData" == data.action) {
                self.databaseFileLocation(data.databaseFileLocation);
                self.snapshotFileLocation(data.snapshotFileLocation);
                self.isPrintHistoryPluginAvailable(data.isPrintHistoryPluginAvailable);
                self.isSpoolManagerInstalled(data.isSpoolManagerInstalled);
                self.isTasmotaInstalled(data.isTasmotaInstalled);
                self.tasmotaPlugs(data.tasmotaPlugs != null ? data.tasmotaPlugs : []);

                if (data.isSpoolManagerInstalled == true) {
                    self.isSpoolManagerInstalledText(
                        "<span style='color:green'>" + gettext("available") + "</span>"
                    );
                } else {
                    self.isSpoolManagerInstalledText(
                        "<span style='color:red'>" + gettext("not available") + "</span>"
                    );
                }
                if (data.isTasmotaInstalled == true) {
                    self.isTasmotaInstalledText(
                        "<span style='color:green'>" + gettext("available") + "</span>"
                    );
                } else {
                    self.isTasmotaInstalledText(
                        "<span style='color:red'>" + gettext("not available") + "</span>"
                    );
                }
                self.isMaintenanceManagerInstalled(
                    data.isMaintenanceManagerInstalled == true
                );
                if (data.isMaintenanceManagerInstalled == true) {
                    self.isMaintenanceManagerInstalledText(
                        "<span style='color:green'>" + gettext("available") + "</span>"
                    );
                } else {
                    self.isMaintenanceManagerInstalledText(
                        "<span style='color:red'>" + gettext("not available") + "</span>"
                    );
                }
                self.currencySymbol(data.currencySymbol);
                self.currencyFormat(data.currencyFormat);

                return;
            }

            if ("missingPlugin" == data.action) {
                // NOT POSSIBLE, because init not done
                if (
                    self.pluginCheckDialog != null &&
                    self.pluginCheckDialog.isInitialized()
                ) {
                    self.pluginCheckDialog.showMissingPluginsDialog(data.message);
                } else {
                    // save message for later use, because binding is also not finished, but we received a message from backend
                    self.missingPluginDialogMessage = data.message;
                }
                return;
            }

            if ("showMessageConfirmDialog" == data.action) {
                // NOT POSSIBLE, because init not done
                if (
                    self.messageConfirmDialog != null &&
                    self.messageConfirmDialog.isInitialized()
                ) {
                    self.messageConfirmDialog.showDialog(data.confirmMessageData);
                } else {
                    // save message for later use, because binding is also not finished, but we received a message from backend
                    self.messageConfirmDialogData = data.confirmMessageData;
                }
                return;
            }

            if ("printFinished" == data.action) {
                self.printJobHistoryExtendedTableHelper.reloadItems();
                self.calendar.load();
                if (data.filamentUsagePending == true && data.printJobItem != null) {
                    self.startFilamentUsagePending(data.printJobItem.databaseId);
                } else {
                    self.stopFilamentUsagePending();
                }
                if (data.printJobItem != null) {
                    self.printJobToShowAfterStartup = data.printJobItem;
                    self.showPrintJobDetailsDialogAction(data.printJobItem, true);
                }
                return;
            }

            // The filament usage booked by SpoolManagerExtended has landed. Drop the hint and
            // refresh the values in place. The dialog is NOT re-shown, that would pull the
            // focus away from whoever is typing in it.
            // MaintenanceManagerProPlus's report has landed: only that field changes, so
            // the open dialog keeps whatever is being typed.
            if ("maintenanceReportArrived" == data.action) {
                var reportJob = self.printJobForEditing();
                if (reportJob != null && reportJob.databaseId() == data.databaseId) {
                    var unsaved = self.printJobEditDialog.hasUnsavedChanges() == true;
                    reportJob.maintenanceReport(data.maintenanceReport);
                    // The spare parts cost comes with the report; the total follows.
                    if (typeof data.sparePartsCost === "number") {
                        reportJob.isCostsAvailable(true);
                        reportJob.sparePartsCost(data.sparePartsCost.toFixed(2));
                    }
                    self.printJobEditDialog.updateMaintenanceReportPresent();
                    if (!unsaved) {
                        self.printJobEditDialog._takeChangeSnapshot();
                    }
                }
                self.printJobHistoryExtendedTableHelper.reloadItems();
                return;
            }

            if ("filamentUsageArrived" == data.action) {
                self.stopFilamentUsagePending();
                if (data.printJobItem != null) {
                    var openJob = self.printJobForEditing();
                    // loose compare on purpose: the id travels as a number here and may be
                    // a string on the item, and a type mismatch would silently skip the refresh
                    if (
                        openJob != null &&
                        openJob.databaseId() == data.printJobItem.databaseId
                    ) {
                        // Replacing the item would overwrite edits made while the backfill was
                        // in flight. The usage values are worth less than the user's typing, so
                        // keep what is on screen and let the table show the booked numbers.
                        if (self.printJobEditDialog.hasUnsavedChanges() == true) {
                            self.printJobHistoryExtendedTableHelper.reloadItems();
                        } else {
                            self.printJobForEditing(new PrintJobItem(data.printJobItem));
                            self.printJobEditDialog.printJobItemForEdit =
                                self.printJobForEditing();
                            // the fresh item knows nothing about the file yet, so ask again -
                            // without this the selection button would stay disabled
                            self.printJobEditDialog._refreshReprintableState();
                            self.printJobEditDialog._takeChangeSnapshot();
                        }
                    }
                }
                return;
            }

            if ("reloadTableItems" == data.action) {
                self.printJobHistoryExtendedTableHelper.reloadItems();
                self.calendar.load();
                return;
            }

            // A print reported as canceled goes on, so its job is gone again.
            if ("printJobRemoved" == data.action) {
                self.stopFilamentUsagePending();
                if (
                    self.printJobToShowAfterStartup != null &&
                    self.printJobToShowAfterStartup.databaseId == data.databaseId
                ) {
                    self.printJobToShowAfterStartup = null;
                }
                var removedJob = self.printJobForEditing();
                if (removedJob != null && removedJob.databaseId() == data.databaseId) {
                    self.printJobEditDialog.closeDialog();
                }
                self.printJobHistoryExtendedTableHelper.reloadItems();
                self.calendar.load();
                return;
            }

            // The image is taken after the job was stored, in the background, so the dialog
            // shown after the print may still show "no image" when it arrives.
            if ("printJobImageUpdated" == data.action) {
                self.printJobHistoryExtendedTableHelper.reloadItems();
                self.printJobEditDialog.refreshSnapshotImage(data.snapshotFilename);
                return;
            }

            if ("closeEditDialog" == data.action) {
                self.printJobEditDialog.closeDialog();
                return;
            }

            if ("csvImportStatus" == data.action) {
                self.csvImportDialog.updateText(data);
                return;
            }

            if ("showPrintJobDialogAfterClientConnection" == data.action) {
                if (data.printJobItem != null) {
                    self.printJobToShowAfterStartup = data.printJobItem;
                    self.showPrintJobDetailsDialogAction(data.printJobItem, true);
                }
                return;
            }

            if ("messagePopUp" == data.action) {
                self.showPopUp(
                    "" + data.popupType,
                    "" + data.title,
                    "" + data.message,
                    data.hide
                );
                return;
            }

            if ("errorPopUp" == data.action) {
                self.showPopUp("error", data.title, "" + data.message);
                return;
            }
        };

        ///////////////////////////////////////////////////// END: OctoPrint Hooks

        ///////////////////////////////////////////////////// START: DIALOG Stuff

        /** Opens the statistics of the shown jobs. */
        self.showStatisticDialog = function () {
            self.statisticDialog.showDialog(
                self.printJobHistoryExtendedTableHelper.getTableQuery(),
                function () {}
            );
        };

        /**
         * Refresh the snapshot and, if asked, the table after the edit dialog closed.
         *
         * @param {boolean} shouldTableReload - Reload the table.
         */
        var printJobDialogCloseHandler = function (shouldTableReload) {
            // refresh snapshotImage
            var printJob = self.printJobForEditing();
            var snapshotImageId = "#" + self.snapshotImageId(printJob);
            var snapshotImage = $(snapshotImageId);
            var snapshotUrl = snapshotImage.attr("src");
            snapshotImage.attr("src", snapshotUrl + "?" + new Date().getTime()); // cache - break

            if (shouldTableReload == true) {
                self.printJobHistoryExtendedTableHelper.reloadItems();
                self.calendar.load();
            }

            if (self.printJobToShowAfterStartup != null) {
                // PrintJob was presented to user and user confirmed
                self.printJobToShowAfterStartup = null;
                self.apiClient.callConfirmPrintJobDialog();
            }
        };

        /**
         * Opens the edit dialog of a job.
         *
         * @param {Object} selectedPrintJobItem - Print job item.
         * @param {boolean} [forceCloseDialog=false] - Tell the server when the dialog shown after a print is closed.
         * @param {Function} [afterClose] - Called once the dialog is closed and gone from the screen.
         */
        self.showPrintJobDetailsDialogAction = function (
            selectedPrintJobItem,
            forceCloseDialog,
            afterClose
        ) {
            if (forceCloseDialog == null) {
                forceCloseDialog = false;
            }
            self.printJobForEditing(
                new PrintJobItem(ko.mapping.toJS(selectedPrintJobItem))
            );
            //            self.printJobEditDialog.showDialog(self.printJobForEditing(), printJobDialogCloseHandler);
            self.printJobEditDialog.showDialog(
                self.printJobForEditing(),
                function (shouldTableReload) {
                    // delegate to default close handler
                    printJobDialogCloseHandler(shouldTableReload);
                    if (forceCloseDialog == true) {
                        self.apiClient.callForceCloseEditDialog(function () {
                            // do nothing
                        });
                    }
                    if (afterClose) {
                        whenModalHidden(
                            self.printJobEditDialog.editPrintJobItemDialog,
                            afterClose
                        );
                    }
                }
            );
        };

        /**
         * Runs then() once a modal is gone from the screen. Bootstrap 2 cannot stack
         * modals, so the next one may only open after the fade-out.
         *
         * @param {Object} dialog - jQuery element of the modal.
         * @param {Function} then - Called once.
         */
        var whenModalHidden = function (dialog, then) {
            if (!dialog.is(":visible")) {
                then();
                return;
            }
            dialog.on("hidden.pjheAfterClose", function (event) {
                // tooltips and the like inside the dialog send "hidden" too
                if (event.target !== dialog[0]) {
                    return;
                }
                dialog.off("hidden.pjheAfterClose");
                then();
            });
        };

        ///////////////////////////////////////////////////// END: DIALOG Stuff

        ///////////////////////////////////////////////////// START: TABLE BEHAVIOR

        /** Load the visible table columns from the browser store. */
        var initTableVisibilities = function () {
            // load all settings from browser storage
            if (!Modernizr.localstorage) {
                // damn!!!
                return false;
            }

            /**
             * Load the visibility of a table column, default visible.
             *
             * @param {string} attributeName - Column attribute.
             */
            var assignVisibility = function (attributeName) {
                var storageKey = "pjhe.table.visible." + attributeName;
                if (localStorage[storageKey] == null) {
                    localStorage[storageKey] = true;
                } else {
                    self.tableAttributeVisibility[attributeName](
                        "true" == localStorage[storageKey]
                    );
                }
                self.tableAttributeVisibility[attributeName].subscribe(
                    function (newValue) {
                        localStorage[storageKey] = newValue;
                    }
                );
            };

            assignVisibility("status");
            assignVisibility("user");
            assignVisibility("date");
            assignVisibility("startDateTime");
            assignVisibility("endDateTime");
            assignVisibility("duration");
            assignVisibility("file");
            assignVisibility("fileName");
            assignVisibility("fileSize");
            assignVisibility("tempBed");
            assignVisibility("tempTool");
            assignVisibility("height");
            assignVisibility("layer");
            assignVisibility("usage");
            assignVisibility("material");
            assignVisibility("vendor");
            assignVisibility("spool");
            assignVisibility("usedLength");
            assignVisibility("usedWeight");
            assignVisibility("note");
            assignVisibility("costs");
            assignVisibility("image");
        };

        /** Opens the edit dialog for a new job entered by hand. */
        self.addNewPrintJobItem = function () {
            //            debugger
            var emptyItem = new PrintJobItem(emptyPrintJobItemAsJson);
            self.printJobForEditing(emptyItem);

            self.printJobEditDialog.showDialog(
                self.printJobForEditing(),
                printJobDialogCloseHandler,
                true
            );
        };

        var loadJobFunction = function (
            tableQuery,
            observableTableModel,
            observableTotalItemCount,
            observableCurrentItemCount
        ) {
            // Every reloadItems() of the table helper lands here, so this is the one place
            // that has to hold back the query for a user without read permission. Present
            // an empty table instead of a 403 in the console.
            if (self.canView() == false) {
                observableTotalItemCount(0);
                observableCurrentItemCount(0);
                observableTableModel([]);
                return;
            }
            // api-call
            self.apiClient.callLoadPrintJobsByQuery(tableQuery, function (responseData) {
                // handle response
                var totalItemCount = responseData["totalItemCount"];
                var allPrintJobs = responseData["allPrintJobs"];
                var dataRows = ko.utils.arrayMap(allPrintJobs, function (data) {
                    return new PrintJobItem(data);
                });
                observableTotalItemCount(totalItemCount);
                observableCurrentItemCount(dataRows.length);
                observableTableModel(dataRows);
            });
        };

        self.printJobHistoryExtendedTableHelper = new PrintJobTableItemHelper(
            loadJobFunction,
            25,
            "printStartDateTime",
            "all",
            true
        );

        ///////////////////////////////////////////////////// START: CALENDAR

        /**
         * Opens a job from the calendar, which only has the slim entries.
         *
         * @param {number} databaseId - Database id of the job.
         * @param {Function} afterClose - Called once the job's dialog is closed.
         */
        var openCalendarJob = function (databaseId, afterClose) {
            self.apiClient.callLoadPrintJob(
                databaseId,
                function (job) {
                    self.showPrintJobDetailsDialogAction(job, false, afterClose);
                },
                function (jqXHR) {
                    if (jqXHR && jqXHR.status == 404) {
                        self.showPopUp(
                            "notice",
                            gettext("Print job not found"),
                            gettext("The print job was deleted in the meantime.")
                        );
                        self.calendar.load();
                    }
                    afterClose();
                }
            );
        };

        /**
         * Switches to the job table, filtered to one day: custom timeframe on that day,
         * every result, no search. The instance filter is shared and stays.
         *
         * @param {string} key - The day, `YYYY-MM-DD`.
         */
        var showDayInJobList = function (key) {
            var tableHelper = self.printJobHistoryExtendedTableHelper;
            var date = PrintJobHistoryExtendedCalendar.tableDate(key);
            // Each of the changes below would query on its own; hold them for one query.
            // A hold from start-up is still waiting for the instance filter, keep that one.
            var holdHere = tableHelper.isLoadHeld == false;
            tableHelper.isLoadHeld = true;
            self.selectedTimeFrame("custom");
            tableHelper.queryStartDate(date);
            tableHelper.queryEndDate(date);
            tableHelper.selectedFilterName("all");
            tableHelper.searchQuery("");
            tableHelper.currentPage(0);
            if (holdHere) {
                tableHelper.releaseLoad();
            }
            $('#pjhe_tabs a[href="#pjhe_tab_jobs"]').tab("show");
        };

        self.calendar = new PrintJobHistoryExtendedCalendarView({
            apiClient: self.apiClient,
            instanceName: self.printJobHistoryExtendedTableHelper.selectedInstanceName,
            changeInstance: function (instanceName) {
                self.printJobHistoryExtendedTableHelper.changeInstanceFilter(
                    instanceName
                );
            },
            knownInstanceNames: self.knownInstanceNames,
            openJob: openCalendarJob,
            showDayInJobList: showDayInJobList,
            dayDialogSelector: "#dialog_printJobHistoryExtended_calendarDay"
        });

        self.printJobHistoryExtendedTableHelper.selectedInstanceName.subscribe(
            function () {
                self.calendar.load();
            }
        );

        /** Reloads the calendar when the plugin's tab comes back into view. */
        self.onAfterTabChange = function (current) {
            if (current == "#tab_plugin_PrintJobHistoryExtended") {
                self.calendar.load();
            }
        };

        ///////////////////////////////////////////////////// END: CALENDAR

        // - timeframe query
        self.allTimeFrames = ko.observableArray([
            {key: "all", label: gettext("all")},
            {key: "custom", label: gettext("custom")},
            {key: "lastWeek", label: gettext("last 7 days")},
            {key: "lastMonth", label: gettext("last 30 days")},
            {key: "lastThreeMonth", label: gettext("last 90 days")},
            {key: "lastYear", label: gettext("last 365 days")}
        ]);

        self.selectedTimeFrame = ko.observable("all");
        self.isCustomTimeFrame = ko.observable(false);

        self.selectedTimeFrame.subscribe(function (newValue) {
            self.isCustomTimeFrame("custom" == newValue);

            if ("custom" == newValue) {
                self.isQueryStartEnabled(true);
                self.isQueryEndEnabled(true);
                return;
            }
            self.isQueryStartEnabled(false);
            self.isQueryEndEnabled(false);
            // calculate new start/end date
            var startDate = new Date(Date.now());
            var endDate = new Date(Date.now());

            if ("lastWeek" == newValue) {
                startDate.setDate(startDate.getDate() - 7);
            } else if ("lastMonth" == newValue) {
                startDate.setDate(startDate.getDate() - 30);
            } else if ("lastThreeMonth" == newValue) {
                startDate.setDate(startDate.getDate() - 90);
            } else if ("lastYear" == newValue) {
                startDate.setDate(startDate.getDate() - 365);
            } else if ("all" == newValue) {
                startDate = null;
                endDate = null;
                self.printJobHistoryExtendedTableHelper.queryStartDate("");
                self.printJobHistoryExtendedTableHelper.queryEndDate("");
            }

            if (startDate != null && endDate != null) {
                var yyyy = startDate.getFullYear().toString();
                var mm = (startDate.getMonth() + 101).toString().slice(-2);
                var dd = (startDate.getDate() + 100).toString().slice(-2);
                self.printJobHistoryExtendedTableHelper.queryStartDate(
                    dd + "." + mm + "." + yyyy
                );

                yyyy = endDate.getFullYear().toString();
                mm = (endDate.getMonth() + 101).toString().slice(-2);
                dd = (endDate.getDate() + 100).toString().slice(-2);
                self.printJobHistoryExtendedTableHelper.queryEndDate(
                    dd + "." + mm + "." + yyyy
                );
            }
            self.printJobHistoryExtendedTableHelper.reloadItems();
        });
        var queryStartViewModel = self.componentFactory.createDateTimePicker(
            "queryStartExtended-date-picker",
            false
        );
        self.printJobHistoryExtendedTableHelper.queryStartDate =
            queryStartViewModel.currentDateTime;
        self.isQueryStartEnabled = queryStartViewModel.isEnabled;
        self.isQueryStartEnabled(false);

        var queryEndViewModel = self.componentFactory.createDateTimePicker(
            "queryEndExtended-date-picker",
            false
        );
        self.printJobHistoryExtendedTableHelper.queryEndDate =
            queryEndViewModel.currentDateTime;
        self.isQueryEndEnabled = queryEndViewModel.isEnabled;
        self.isQueryEndEnabled(false);

        /**
         * URL to export all jobs.
         *
         * @param {string} exportType - `CSV`.
         * @returns {(string|boolean)} URL, false without jobs.
         */
        self.exportUrl = function (exportType) {
            if (self.printJobHistoryExtendedTableHelper.items().length > 0) {
                var defaultURL = self.apiClient.getExportUrl(exportType);
                return defaultURL;
            } else {
                return false;
            }
        };
        self.exportedSelectedURL = ko.observable();

        // Will be filled by table-item checkbox-subscriber
        self.selectedDatabaseIdsAsCSV = "";

        /** Deletes the selected jobs after asking. */
        self.deleteSelectedPrintJobs = function () {
            if (self.selectedDatabaseIdsAsCSV.trim().length > 1) {
                var result = confirm(
                    _.sprintf(
                        gettext(
                            "Do you really want to delete all %(count)s selected print jobs?"
                        ),
                        {
                            count: self.printJobHistoryExtendedTableHelper.selectedTableItems()
                                .length
                        }
                    )
                );
                if (result == true) {
                    self.apiClient.callRemovePrintJob(
                        "0?databaseIds=" + self.selectedDatabaseIdsAsCSV,
                        function () {
                            self.printJobHistoryExtendedTableHelper.selectedTableItems.removeAll();
                            self.printJobHistoryExtendedTableHelper.reloadItems();
                        }
                    );
                }
            }
            return false;
        };

        /** Opens the slicer settings comparison of the selected jobs. */
        self.compareSelectedPrintJobs = function () {
            if (self.selectedDatabaseIdsAsCSV.split(",").length >= 2) {
                self.compareSlicerSettingsDialog.showDialog(
                    self.selectedDatabaseIdsAsCSV,
                    function () {
                        // nothing special to do here
                    }
                );
            }
            return false;
        };

        self.printJobHistoryExtendedTableHelper.selectedTableItems.subscribe(
            function (newValue) {
                var newCSVUrl = self.apiClient.getExportUrl("CSV");
                if (newValue != null && newValue.length > 0) {
                    var databaseIds = "";
                    for (var itemIndex = 0; itemIndex < newValue.length; itemIndex++) {
                        databaseIds = databaseIds + newValue[itemIndex].databaseId();
                        if (itemIndex + 1 < newValue.length) {
                            databaseIds = databaseIds + ",";
                        }
                    }
                    newCSVUrl = newCSVUrl + "?databaseIds=" + databaseIds;
                    self.selectedDatabaseIdsAsCSV = databaseIds;
                }

                self.exportedSelectedURL(newCSVUrl);
            }
        );

        /**
         * URL of a job's image, with a cache breaker.
         *
         * @param {Object} printJobItem - Print job item.
         * @returns {string} URL.
         */
        self.snapshotUrl = function (printJobItem) {
            return (
                self.apiClient.getSnapshotUrl(printJobItem.snapshotFilename()) +
                "?" +
                new Date().getTime()
            );
        };

        /**
         * Element id of a job's image.
         *
         * @param {Object} printJobItem - Print job item.
         * @returns {string} Id.
         */
        self.snapshotImageId = function (printJobItem) {
            return "pjh-imageid-" + printJobItem.databaseId();
        };

        /** Clears the search field and reloads the table. */
        self.clearTableSearchQuery = function () {
            self.printJobHistoryExtendedTableHelper.searchQuery("");
            self.printJobHistoryExtendedTableHelper.reloadItems();
        };

        self.printJobHistoryExtendedTableHelper.searchQuery.subscribe(function () {
            self.printJobHistoryExtendedTableHelper.reloadItems();
            // if (newValue != null && newValue.length > 2){
            //     self.printJobHistoryExtendedTableHelper.reloadItems();
            // }
        });

        ///////////////////////////////////////////////////// END: TABLE BEHAVIOR
    }

    /* view model class, parameters for constructor, container to bind to
     * Please see http://docs.octoprint.org/en/master/plugins/viewmodels.html#registering-custom-viewmodels for more details
     * and a full list of the available options.
     */
    OCTOPRINT_VIEWMODELS.push({
        construct: PrintjobhistoryExtendedViewModel,
        // ViewModels your plugin depends on, e.g. loginStateViewModel, settingsViewModel, ...
        dependencies: [
            "loginStateViewModel",
            "settingsViewModel",
            "accessViewModel",
            "printerStateViewModel"
        ],
        // Elements to bind to, e.g. #settings_plugin_PrintJobHistory, #tab_plugin_PrintJobHistoryExtended, ...
        elements: [
            document.getElementById("tab_printJobHistoryExtended"),
            document.getElementById("settings_printJobHistoryExtended"),
            document.getElementById("modal-dialogs-printJobHistoryExtended")
        ]
    });
});
