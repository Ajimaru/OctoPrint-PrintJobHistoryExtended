/**
 * Dialog with the statistics of the print jobs matching the table filter.
 *
 * Author: Ajimaru, based on work of OllisGit
 * License: AGPLv3
 */

/**
 * Statistics of the shown print jobs.
 *
 * @constructor
 */
// eslint-disable-next-line no-unused-vars -- used by the plugin's other JS files
function StatisticDialog() {
    "use strict";

    var self = this;

    self.apiClient = null;

    self.statisticDialog = null;
    self.closeDialogHandler = null;

    self.printJobCount = ko.observable();
    self.query = ko.observable();
    self.fromToDate = ko.observable();
    self.duration = ko.observable();
    self.usedLenght = ko.observable();
    self.usedWeight = ko.observable();
    self.fileSize = ko.observable();
    self.printResults = ko.observable();
    self.materials = ko.observable();
    self.spools = ko.observable();

    /////////////////////////////////////////////////////////////////////////////////////////////////// INIT

    /**
     * Keeps the API client for later calls.
     *
     * @param {Object} apiClient - PrintJobHistoryExtendedAPIClient.
     */
    this.init = function (apiClient) {
        self.apiClient = apiClient;

        self.statisticDialog = $("#dialog_printJobHistoryExtended_statistic");
    };

    /**
     * Whether init() has run.
     *
     * @returns {boolean} True once initialized.
     */
    this.isInitialized = function () {
        return self.apiClient != null;
    };

    /////////////////////////////////////////////////////////////////////////////////////////////////// SHOW DIALOG
    /**
     * Loads the statistics for the table's filter and opens the dialog.
     *
     * @param {Object} tableQuery - Filter and timeframe of the table.
     * @param {function(boolean)} closeDialogHandler - Called on close.
     */
    this.showDialog = function (tableQuery, closeDialogHandler) {
        self.tableQuery = tableQuery;
        self.closeDialogHandler = closeDialogHandler;

        self.statisticDialog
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

        //        self.busyIcon(true);
        self.loadStatistics();
    };

    /////////////////////////////////////////////////////////////////////////////////////////////////// SOME FUNCTIONs
    /** Loads the statistics for the stored query. */
    self.loadStatistics = function () {
        self.apiClient.callLoadStatisticsByQuery(
            self.tableQuery,
            function (responseData) {
                self.printJobCount(responseData["printJobCount"]);
                self.query(responseData["query"]);
                self.fromToDate(responseData["fromToDate"]);
                self.duration(responseData["duration"]);
                self.usedLenght(responseData["usedLength"]);
                self.usedWeight(responseData["usedWeight"]);
                self.fileSize(responseData["fileSize"]);
                self.printResults(responseData["printStatus"]);
                self.materials(responseData["material"]);
                self.spools(responseData["spools"]);
            }
        );
    };

    /////////////////////////////////////////////////////////////////////////////////////////////////// CLOSE
    /** Closes the dialog. */
    this.closeDialog = function () {
        self.statisticDialog.modal("hide");

        self.closeDialogHandler();
    };
}
