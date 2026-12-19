/**
 * Dialog that compares the slicer settings of several print jobs.
 *
 * Author: Ajimaru, based on work of OllisGit
 * License: AGPLv3
 */

/**
 * Compares the slicer settings of the selected print jobs.
 *
 * @constructor
 */
// eslint-disable-next-line no-unused-vars -- used by the plugin's other JS files
function CompareSlicerSettingsDialog() {
    "use strict";

    var self = this;

    self.apiClient = null;
    self.busyIndicatorActive = null;

    self.compareSlicerSettingsDialog = null;
    self.closeDialogHandler = null;

    self.selectedJobs = null;
    // self.printJobCount = ko.observable();
    self.compareResultTableHeaders = ko.observableArray();
    self.compareResultTableItems = ko.observableArray();

    /////////////////////////////////////////////////////////////////////////////////////////////////// INIT

    /**
     * Keeps the API client and the busy indicator.
     *
     * @param {Object} apiClient - PrintJobHistoryExtendedAPIClient.
     * @param {Function} busyIndicatorActive - Observable shown while loading.
     */
    this.init = function (apiClient, busyIndicatorActive) {
        self.apiClient = apiClient;
        self.busyIndicatorActive = busyIndicatorActive;
        self.compareSlicerSettingsDialog = $(
            "#dialog_printJobHistoryExtended_compareSlicerSettings"
        );
    };

    /**
     * Whether init() has run.
     *
     * @returns {boolean} True once initialized.
     */
    this.isInitialized = function () {
        return self.apiClient != null;
    };

    /**
     * Colour of a value: red when it differs from the first job, blue when the job lacks the key.
     *
     * @param {Object} settingsJob - Value with its `isDifferent` flag.
     * @returns {string} CSS colour.
     */
    this.getDiffColor = function (settingsJob) {
        var color = "black";
        if (settingsJob["isDifferent"]) {
            if (settingsJob["isDifferent"] == "yes") {
                color = "red";
            } else if (settingsJob["isDifferent"] == "notPresent") {
                color = "blue";
            }
        }
        return color;
    };

    /////////////////////////////////////////////////////////////////////////////////////////////////// SHOW DIALOG
    /**
     * Loads the comparison and opens the dialog.
     *
     * @param {string} selectedJobIds - Job ids, comma separated.
     * @param {function(boolean)} closeDialogHandler - Called on close.
     */
    this.showDialog = function (selectedJobIds, closeDialogHandler) {
        // Workflow
        // - Load compare result
        // - Setup table/compare model
        // - show compare dialog

        self.selectedJobs = selectedJobIds;
        self.closeDialogHandler = closeDialogHandler;

        // Clear compare table
        self.compareResultTableHeaders([]);
        self.compareResultTableItems([]);

        self.loadSlicerSettingsCompareResult();
    };

    /** Open the slicer settings compare dialog. */
    self._openDialog = function () {
        self.compareSlicerSettingsDialog
            .modal({
                //minHeight: function() { return Math.max($.fn.modal.defaults.maxHeight() - 80, 250); }
                keyboard: true,
                clickClose: false,
                showClose: false,
                backdrop: true
                //            backdrop: "static"
            })
            .css({
                "width": "auto",
                "margin-left": function () {
                    return -($(this).width() / 2);
                }
            });
    };

    /////////////////////////////////////////////////////////////////////////////////////////////////// SOME FUNCTIONs
    /** Loads the slicer settings of the selected jobs. */
    self.loadSlicerSettingsCompareResult = function () {
        self.busyIndicatorActive(true);
        self.apiClient.callCompareSlicerSettings(
            self.selectedJobs,
            function (responseData) {
                var compareResult = JSON.parse(responseData);
                // Fill headers
                self.compareResultTableHeaders.push({fileName: gettext("Keys")});
                for (let slicerSettingJob of compareResult.slicerSettingsJobList) {
                    self.compareResultTableHeaders.push({
                        fileName: slicerSettingJob.fileName
                    });
                }
                // Fill rows
                for (let currentKey of compareResult.allKeys) {
                    var rowItem = [{value: currentKey}];
                    for (let currentJob of compareResult.slicerSettingsJobList) {
                        var keyValue = currentJob.keyValuesSettings[currentKey];
                        rowItem.push(keyValue);
                    }
                    self.compareResultTableItems.push({row: rowItem});
                }
                self.busyIndicatorActive(false);
                self._openDialog();
            }
        );
    };

    /////////////////////////////////////////////////////////////////////////////////////////////////// CLOSE
    /** Closes the dialog. */
    this.closeDialog = function () {
        self.compareSlicerSettingsDialog.modal("hide");

        self.closeDialogHandler();
    };
}
