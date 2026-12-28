/**
 * The table settings that are kept in the browser: visible columns and page size.
 *
 * Author: Ajimaru, based on work of OllisGit
 * License: AGPLv3
 */

/**
 * Applies the table settings stored in this browser and stores every change of them.
 *
 * @param {Object} tableHelper - PrintJobTableItemHelper of the print job table.
 * @param {Object} columnVisibility - One observable per column, true if it is visible.
 */
// eslint-disable-next-line no-unused-vars -- used by the plugin's other JS files
function printJobHistoryExtendedKeepInBrowser(tableHelper, columnVisibility) {
    "use strict";

    // "pjhe.", not "pjh.": the original PrintJobHistory uses "pjh." on the same origin
    var KEY_PREFIX = "pjhe.table.";
    var DEFAULT_PAGE_SIZE = "25";
    var COLUMNS = [
        "status",
        "user",
        "date",
        "startDateTime",
        "endDateTime",
        "duration",
        "file",
        "fileName",
        "fileSize",
        "tempBed",
        "tempTool",
        "height",
        "layer",
        "usage",
        "material",
        "vendor",
        "spool",
        "usedLength",
        "usedWeight",
        "note",
        "costs",
        "image"
    ];

    if (!Modernizr.localstorage) {
        return;
    }

    /**
     * Keep the visibility of a column, visible by default.
     *
     * @param {string} name - Column name.
     */
    function keepVisibility(name) {
        var storageKey = KEY_PREFIX + "visible." + name;
        if (localStorage[storageKey] == null) {
            localStorage[storageKey] = true;
        } else {
            columnVisibility[name]("true" == localStorage[storageKey]);
        }
        columnVisibility[name].subscribe(function (isVisible) {
            localStorage[storageKey] = isVisible;
        });
    }

    /** Keep the number of rows per page. */
    function keepPageSize() {
        var storageKey = KEY_PREFIX + "selectedPageSize";
        if (localStorage[storageKey] == null) {
            localStorage[storageKey] = DEFAULT_PAGE_SIZE;
        } else {
            tableHelper.selectedPageSize(localStorage[storageKey]);
        }
        tableHelper.selectedPageSize.subscribe(function (pageSize) {
            localStorage[storageKey] = pageSize;
        });
    }

    COLUMNS.forEach(keepVisibility);
    keepPageSize();
}
