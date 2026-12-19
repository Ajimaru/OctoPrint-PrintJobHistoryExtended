/**
 * Paging, sorting, filtering and selection of the print job table.
 *
 * Author: Ajimaru, based on work of OllisGit
 * License: AGPLv3
 */

/**
 * Keeps the table state and asks for the matching items whenever it changes.
 *
 * @constructor
 * @param {Function} loadItemsFunction - Called with the query and the observables for the
 *     items, the total and the current item count, which it fills.
 * @param {(number|string)} defaultPageSize - Rows per page, or `all`.
 * @param {string} defaultSortColumn - Column sorted by.
 * @param {string} defaultFilterName - `all`, `onlySuccess` or `onlyFailed`.
 * @param {boolean} [holdInitialLoad] - True: no query is sent until releaseLoad() is called.
 */
// eslint-disable-next-line no-unused-vars -- used by the plugin's other JS files
function PrintJobTableItemHelper(
    loadItemsFunction,
    defaultPageSize,
    defaultSortColumn,
    defaultFilterName,
    holdInitialLoad
) {
    "use strict";

    var self = this;

    // "all" used to be turned into the current totalItemCount, which is still 0 when a
    // stored "all" gets applied during startup - the table then asked for zero rows.
    /**
     * Convert a page size choice to a number; "all" becomes 0.
     *
     * @param {string} selectedPageSize - Page size choice.
     * @returns {number} Page size.
     */
    function _toPageSize(selectedPageSize) {
        return "all" == selectedPageSize ? 0 : parseInt(selectedPageSize, 10);
    }

    self.loadItemsFunction = loadItemsFunction;
    self.items = ko.observableArray([]);
    self.totalItemCount = ko.observable(0);
    self.currentItemCount = ko.observable(0);
    self.selectedTableItems = ko.observableArray();
    self.allSelectedCheckbox = ko.observable(false); // checkbox

    // paging
    self.pageSizeOptions = ko.observableArray([10, 25, 50, 100, "all"]);
    self.selectedPageSize = ko.observable(defaultPageSize);
    // pageSize 0 stands for "all": the pager below already treats 0 as a single page
    self.pageSize = ko.observable(_toPageSize(defaultPageSize));
    self.currentPage = ko.observable(0);
    // Sorting
    self.sortColumn = ko.observable(defaultSortColumn);
    self.sortOrder = ko.observable("desc");
    // Filterinng
    self.filterOptions = ["all", "onlySuccess", "onlyFailed"];
    self.selectedFilterName = ko.observable(defaultFilterName);
    // Instance filter, only meaningful when several OctoPrint instances share one database
    self.selectedInstanceName = ko.observable("all");
    // Date
    self.queryStartDate = ko.observable(null);
    self.queryEndDate = ko.observable(null);
    self.searchQuery = ko.observable("");

    self.isInitialLoadDone = false;
    // The initial filter is only known after an async request. Without the hold the table asks
    // once with the default filter and once with the real one, and the answers can arrive swapped.
    self.isLoadHeld = holdInitialLoad === true;

    /** Sends the query held back since start-up. */
    self.releaseLoad = function () {
        if (self.isLoadHeld == false) {
            return;
        }
        self.isLoadHeld = false;
        self._loadItems();
    };

    /**
     * Selects or clears every row of the page.
     *
     * @param {boolean} checkedValue - State of the header checkbox.
     */
    self.selectAll = function (checkedValue) {
        if (checkedValue == false) {
            self.selectedTableItems.removeAll();
        } else {
            self.selectedTableItems.removeAll();
            ko.utils.arrayPushAll(self.selectedTableItems, self.items());
        }
    };

    /**
     * Keeps the header checkbox in step with a row checkbox.
     *
     * @param {boolean} checkedValue - State of the row checkbox.
     */
    self.singleSelect = function (checkedValue) {
        if (checkedValue == true) {
            self.allSelectedCheckbox(true);
        } else {
            if (self.selectedTableItems().length == 0) {
                self.allSelectedCheckbox(false);
            }
        }
    };

    // ############################################################################################### private functions
    /** Load the current table page, unless loading is held. */
    self._loadItems = function () {
        if (self.isLoadHeld) {
            return;
        }
        var tableQuery = self.getTableQuery();
        self.loadItemsFunction(
            tableQuery,
            self.items,
            self.totalItemCount,
            self.currentItemCount
        );
    };

    /**
     * The current query: paging, sort, filter, timeframe, search and instance.
     *
     * @returns {Object} Query parameters for the server.
     */
    self.getTableQuery = function () {
        var from = Math.max(self.currentPage() * self.pageSize(), 0);
        // same "no limit" value the backend uses for its own full-table queries
        var to = self.pageSize() === 0 ? 999999 : self.pageSize();
        var tableQuery = {
            from: from,
            to: to,
            sortColumn: self.sortColumn(),
            sortOrder: self.sortOrder(),
            filterName: self.selectedFilterName(),
            startDate: self.queryStartDate() == null ? "" : self.queryStartDate(),
            endDate: self.queryEndDate() == null ? "" : self.queryEndDate(),
            searchQuery: self.searchQuery() == null ? "" : self.searchQuery(),
            instanceName:
                self.selectedInstanceName() == null ? "all" : self.selectedInstanceName()
        };
        return tableQuery;
    };

    self.currentPage.subscribe(function () {
        self._loadItems();
    });

    self.selectedPageSize.subscribe(function (newPageSize) {
        self.currentPage(0);
        self.pageSize(_toPageSize(newPageSize));
        self._loadItems();
    });

    // ################################################################################################ public functions

    /** Loads the items for the current query again. */
    self.reloadItems = function () {
        self.allSelectedCheckbox(false);
        self.selectedTableItems.removeAll();
        self._loadItems();
    };

    self.paginatedItems = ko.dependentObservable(function () {
        if (self.items() === undefined) {
            return [];
        }
        // the initial load must not depend on the page size, "all" (0) skipped it before
        if (self.isInitialLoadDone == false) {
            self.isInitialLoadDone = true;
            self._loadItems();
        }
        return self.items();
    });
    /**
     * Sorts by a column; the same column again flips the order.
     *
     * @param {string} newSortColumn - Column name.
     */
    self.changeSortOrder = function (newSortColumn) {
        if (newSortColumn == self.sortColumn()) {
            // toggle
            if ("desc" == self.sortOrder()) {
                self.sortOrder("asc");
            } else {
                self.sortOrder("desc");
            }
        } else {
            self.sortColumn(newSortColumn);
            self.sortOrder("asc");
        }
        self.currentPage(0);
        self._loadItems();
    };

    /**
     * Label of the sort order next to a column.
     *
     * @param {string} sortColumn - Column name.
     * @returns {string} `(ascending)`, `(descending)` or empty.
     */
    self.sortOrderLabel = function (sortColumn) {
        if (sortColumn == self.sortColumn()) {
            // toggle
            if ("desc" == self.sortOrder()) {
                return gettext("(descending)");
            } else {
                return gettext("(ascending)");
            }
        }
        return "";
    };

    /**
     * Shows all, only successful or only failed prints.
     *
     * @param {string} newFilterName - `all`, `onlySuccess` or `onlyFailed`.
     */
    self.changeFilter = function (newFilterName) {
        self.selectedFilterName(newFilterName);
        self.currentPage(0);
        self._loadItems();
    };

    /**
     * Whether a result filter is active.
     *
     * @param {string} filterName - Filter name.
     * @returns {boolean} True when selected.
     */
    self.isFilterSelected = function (filterName) {
        return self.selectedFilterName() == filterName;
    };

    /**
     * Shows the jobs of one instance, or of all, in a shared database.
     *
     * @param {string} newInstanceName - Instance name or `all`.
     */
    self.changeInstanceFilter = function (newInstanceName) {
        self.selectedInstanceName(newInstanceName);
        self.currentPage(0);
        self._loadItems();
    };

    /**
     * Whether an instance filter is active.
     *
     * @param {string} instanceName - Instance name.
     * @returns {boolean} True when selected.
     */
    self.isInstanceFilterSelected = function (instanceName) {
        return self.selectedInstanceName() == instanceName;
    };

    /**
     * Shows a page of the table.
     *
     * @param {number} newPage - Page number, from 0.
     */
    self.changePage = function (newPage) {
        if (newPage < 0 || newPage > self.lastPage()) return;
        self.currentPage(newPage);
    };

    /** Shows the previous page. */
    self.prevPage = function () {
        if (self.currentPage() > 0) {
            self.currentPage(self.currentPage() - 1);
        }
    };
    /** Shows the next page. */
    self.nextPage = function () {
        if (self.currentPage() < self.lastPage()) {
            self.currentPage(self.currentPage() + 1);
        }
    };
    self.lastPage = ko.dependentObservable(function () {
        return self.pageSize() === 0
            ? 0
            : Math.ceil(self.totalItemCount() / self.pageSize()) - 1;
    });

    self.pages = ko.dependentObservable(function () {
        var pages = [];
        var i;

        if (self.pageSize() === 0) {
            pages.push({number: 0, text: 1});
        } else if (self.lastPage() < 7) {
            for (i = 0; i < self.lastPage() + 1; i++) {
                pages.push({number: i, text: i + 1});
            }
        } else {
            pages.push({number: 0, text: 1});
            if (self.currentPage() < 5) {
                for (i = 1; i < 5; i++) {
                    pages.push({number: i, text: i + 1});
                }
                pages.push({number: -1, text: "…"});
            } else if (self.currentPage() > self.lastPage() - 5) {
                pages.push({number: -1, text: "…"});
                for (i = self.lastPage() - 4; i < self.lastPage(); i++) {
                    pages.push({number: i, text: i + 1});
                }
            } else {
                pages.push({number: -1, text: "…"});
                for (i = self.currentPage() - 1; i <= self.currentPage() + 1; i++) {
                    pages.push({number: i, text: i + 1});
                }
                pages.push({number: -1, text: "…"});
            }
            pages.push({number: self.lastPage(), text: self.lastPage() + 1});
        }
        return pages;
    });
}
