/**
 * Dialog for a server message that has to be confirmed once.
 *
 * Author: Ajimaru, based on work of OllisGit
 * License: AGPLv3
 */

/**
 * Shows a message from the server until the user confirms it.
 *
 * @constructor
 */
// eslint-disable-next-line no-unused-vars -- used by the plugin's other JS files
function PrintJobHistoryExtendedPluginMessageConfirmDialog() {
    "use strict";

    var self = this;

    self.apiClient = null;
    // kept for symmetry with the other dialogs, but never read here; undeclared it used to
    // overwrite the PluginCheckDialog's settings reference

    self.messageConfirmDialog = null;
    self.confirmMessageExtended = null;
    self.confirmButton = null;

    /**
     * Keeps the API client and the plugin settings.
     *
     * @param {Object} apiClient - PrintJobHistoryExtendedAPIClient.
     * @param {Object} _pluginSettings - The plugin's settings observables.
     */
    self.init = function (apiClient, _pluginSettings) {
        self.apiClient = apiClient;
        self.messageConfirmDialog = $("#dialog_printJobHistoryExtended_messageConfirm");
        self.confirmMessageExtended = $(
            "#confirmMessageExtended",
            self.messageConfirmDialog
        );
        self.confirmButton = $("#pjhe_confirmmessage_button", self.messageConfirmDialog);
        self.cancelButton = $("#pjhe_cancel_button", self.messageConfirmDialog);
    };

    /**
     * Whether init() has run.
     *
     * @returns {boolean} True once initialized.
     */
    this.isInitialized = function () {
        return self.apiClient != null;
    };

    /** Closes the dialog. */
    this.hideDialog = function () {
        self.messageConfirmDialog.modal("hide");
    };

    /**
     * Opens the dialog; confirming tells the server not to show it again.
     *
     * @param {Object} messageConfirmData - Title and message.
     */
    this.showDialog = function (messageConfirmData) {
        if (
            self.messageConfirmDialog != null &&
            self.messageConfirmDialog.is(":visible")
        ) {
            return;
        }

        //
        var dialogMessage =
            "<h1>" +
            messageConfirmData.title +
            "</h1>" +
            "<span>" +
            messageConfirmData.message +
            "</span>";

        self.confirmMessageExtended.html(dialogMessage);

        self.confirmButton.unbind("click");
        self.confirmButton.bind("click", function () {
            self.apiClient.callConfirmMessageDialog();
            self.hideDialog();
        });

        self.cancelButton.unbind("click");
        self.cancelButton.bind("click", function () {
            self.hideDialog();
        });

        self.messageConfirmDialog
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
}
