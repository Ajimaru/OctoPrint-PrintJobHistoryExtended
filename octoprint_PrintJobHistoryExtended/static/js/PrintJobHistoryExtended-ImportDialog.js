/**
 * Dialog that follows a CSV import: progress, backups made and messages.
 *
 * Author: Ajimaru, based on work of OllisGit
 * License: AGPLv3
 */

/**
 * Status dialog of the CSV import.
 *
 * @constructor
 */
// eslint-disable-next-line no-unused-vars -- used by the plugin's other JS files
function PrintJobHistoryExtendedImportDialog() {
    "use strict";

    var self = this;

    this.apiClient = null;

    this.importPrintJobItemDialog = null;
    this.closeDialogHandler = null;

    this.importInProgress = ko.observable(false);
    this.importStatus = ko.observable();
    this.currentLineNumber = ko.observable();
    this.backupFilePath = ko.observable();
    this.backupSnapshotFilePath = ko.observable();
    this.successMessages = ko.observable();
    this.errorMessages = ko.observable();
    this.shouldTableReload = false;
    /////////////////////////////////////////////////////////////////////////////////////////////////// INIT

    /**
     * Keeps the API client for later calls.
     *
     * @param {Object} apiClient - PrintJobHistoryExtendedAPIClient.
     */
    this.init = function (apiClient) {
        self.apiClient = apiClient;

        self.importPrintJobItemDialog = $(
            "#dialog_printJobHistoryExtended_csvImportStatus"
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

    /////////////////////////////////////////////////////////////////////////////////////////////////// SHOW DIALOG
    /**
     * Opens the dialog while the import runs.
     *
     * @param {function(boolean)} closeDialogHandler - Called on close; true when the table should reload.
     */
    this.showDialog = function (closeDialogHandler) {
        self.closeDialogHandler = closeDialogHandler;

        // reset message
        self.importInProgress(false);
        self.importStatus("");
        self.currentLineNumber("");
        self.backupFilePath("");
        self.backupSnapshotFilePath("");
        self.successMessages("");
        self.errorMessages("");
        self.shouldTableReload = false;

        self.importPrintJobItemDialog
            .modal({
                //minHeight: function() { return Math.max($.fn.modal.defaults.maxHeight() - 80, 250); }
                keyboard: false,
                clickClose: false,
                showClose: false,
                backdrop: "static"
            })
            .css({
                "width": "auto",
                "margin-left": function () {
                    return -($(this).width() / 2);
                }
            });
    };

    /////////////////////////////////////////////////////////////////////////////////////////////////// UPDATE TEXT
    /**
     * Tells what an import has done.
     *
     * @param {Object} result - `importedPrintJobCount`, `skippedExistingCount` and
     *     `skippedOtherInstanceCount` of the server.
     * @param {string} importMode - `append` or `replace`.
     * @returns {string} Result.
     */
    this.resultText = function (result, importMode) {
        var texts = [
            [
                importMode == "replace"
                    ? gettext(
                          "The print jobs were replaced by %(count)s print job(s) of the file."
                      )
                    : gettext("%(count)s print job(s) were added."),
                result.importedPrintJobCount
            ]
        ];
        if (result.skippedExistingCount > 0) {
            texts.push([
                gettext("%(count)s were already there."),
                result.skippedExistingCount
            ]);
        }
        if (result.skippedOtherInstanceCount > 0) {
            texts.push([
                gettext("%(count)s of other printers were left out."),
                result.skippedOtherInstanceCount
            ]);
        }
        return texts
            .map(function (text) {
                return _.sprintf(text[0], {count: text[1]});
            })
            .join(" ");
    };

    /**
     * Shows a status update pushed by the server (`csvImportStatus`).
     *
     * @param {Object} importData - Status, line number, backup paths, counts and errors.
     */
    this.updateText = function (importData) {
        var errorMessage = "";

        if (importData.importStatus) {
            self.importStatus(
                importData.importStatus == "finished"
                    ? gettext("finished")
                    : gettext("running")
            );
            switch (importData.importStatus) {
                case "running":
                    self.currentLineNumber(importData.currenLineNumber);
                    errorMessage = importData.errorCollection.join("\n");
                    self.errorMessages(errorMessage);
                    self.importInProgress(true);
                    break;
                case "finished":
                    // Final message statistic
                    self.importInProgress(false);
                    self.backupFilePath(importData.backupFilePath);
                    self.backupSnapshotFilePath(importData.backupSnapshotFilePath);
                    self.currentLineNumber("");
                    self.successMessages(
                        importData.errorCollection.length > 0
                            ? gettext("No print jobs were imported.")
                            : self.resultText(importData, importData.importMode)
                    );
                    errorMessage = importData.errorCollection.join("\n");
                    self.errorMessages(errorMessage);

                    self.shouldTableReload = true;
                    break;
                default:
            }
        }
        return;
    };

    /////////////////////////////////////////////////////////////////////////////////////////////////// CLOSE
    /** Closes the dialog and calls the close handler. */
    this.closeDialog = function () {
        self.importPrintJobItemDialog.modal("hide");

        self.closeDialogHandler(self.shouldTableReload);
    };
}
