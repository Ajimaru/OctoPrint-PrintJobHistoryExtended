/**
 * The notification that the external database waits for its scheme upgrade.
 *
 * Author: Ajimaru, based on work of OllisGit
 * License: AGPLv3
 */

/**
 * Shows a yellow notification that stays until the upgrade is done or the user closes it.
 *
 * @param {Function} isUpgradeNeeded - Observable, true while the upgrade is pending.
 * @param {Function} openStorage - Opens the Storage tab of the plugin settings.
 */
// eslint-disable-next-line no-unused-vars -- used by the plugin's other JS files
function printJobHistoryExtendedSchemeNotice(isUpgradeNeeded, openStorage) {
    "use strict";

    var notice = null;

    /**
     * Show or remove the notification.
     *
     * @param {boolean} needed - Whether the upgrade is pending.
     */
    function update(needed) {
        if (!needed) {
            if (notice != null) {
                notice.remove();
            }
            return;
        }
        if (notice != null) {
            return;
        }
        notice = new PNotify({
            title: "Print Job History Extended",
            text:
                gettext(
                    "The scheme of the external database is outdated. Press 'Upgrade database scheme' in the plugin settings."
                ) +
                '<br><a href="#">' +
                gettext("Open the Storage settings") +
                "</a>",
            type: "notice",
            hide: false,
            after_close: function () {
                notice = null;
            }
        });
        notice.get().on("click", "a", function () {
            openStorage();
            return false;
        });
    }

    isUpgradeNeeded.subscribe(update);
    update(isUpgradeNeeded());
}
