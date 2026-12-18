/**
 * Dialog that names optional plugins that are missing.
 *
 * Author: Ajimaru, based on work of OllisGit
 * License: AGPLv3
 */

/**
 * Hint about missing optional plugins, with a switch to turn the check off.
 *
 * @constructor
 */
// eslint-disable-next-line no-unused-vars -- used by the plugin's other JS files
function PrintJobHistoryExtendedPluginCheckDialog() {
    "use strict";

    var self = this;

    self.apiClient = null;
    // declared per dialog: the MessageConfirmDialog assigns the same name, and its init()
    // runs after this one, so undeclared both dialogs shared a single global
    var myPluginSettings = null;

    self.missingPluginsDialog = null;
    self.missingPluginMessageExtended = null;
    self.confirmButton = null;
    self.deactivatePluginCheck = ko.observable(false);

    /**
     * Keeps the API client and the plugin settings.
     *
     * @param {Object} apiClient - PrintJobHistoryExtendedAPIClient.
     * @param {Object} pluginSettings - The plugin's settings observables.
     */
    self.init = function (apiClient, pluginSettings) {
        self.apiClient = apiClient;
        myPluginSettings = pluginSettings;
        self.missingPluginsDialog = $("#dialog_printJobHistoryExtended_missingPlugins");
        self.missingPluginMessageExtended = $("#missingPluginMessageExtended");
        self.confirmButton = $("button.btn-confirm", self.missingPluginsDialog);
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
        self.missingPluginsDialog.modal("hide");
    };

    /**
     * Opens the dialog unless it is shown already.
     *
     * @param {string} dialogMessage - HTML list of the missing plugins from the server.
     */
    this.showMissingPluginsDialog = function (dialogMessage) {
        if (
            self.missingPluginsDialog != null &&
            self.missingPluginsDialog.is(":visible")
        ) {
            return;
        }

        self.missingPluginMessageExtended.html(dialogMessage);

        self.confirmButton.unbind("click");
        self.confirmButton.bind("click", function () {
            var disableCheck = self.deactivatePluginCheck();
            if (disableCheck == true) {
                myPluginSettings.pluginCheckActivated(false);
                self.apiClient.callDeactivatePluginCheck();
            }
            self.hideDialog();
        });

        self.missingPluginsDialog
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
