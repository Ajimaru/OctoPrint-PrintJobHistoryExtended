/**
 * REST client for the Print Job History Extended blueprint routes.
 *
 * Author: Ajimaru, based on work of OllisGit
 * License: AGPLv3
 */

/**
 * Builds the plugin's URLs and calls its blueprint routes.
 *
 * @constructor
 * @param {string} pluginId - Plugin identifier.
 * @param {string} baseUrl - OctoPrint's base URL.
 */
// eslint-disable-next-line no-unused-vars -- used by the plugin's other JS files
function PrintJobHistoryExtendedAPIClient(pluginId, baseUrl) {
    "use strict";

    this.pluginId = pluginId;
    this.baseUrl = baseUrl;

    // see https://gomakethings.com/how-to-build-a-query-string-from-an-object-with-vanilla-js/
    /**
     * Build a URL query string from a data object; a string is returned as-is.
     *
     * @param {Object|string} data - Query values.
     * @returns {string} Query string.
     */
    var _buildRequestQuery = function (data) {
        // If the data is already a string, return it as-is
        if (typeof data === "string") return data;

        // Create a query array to hold the key/value pairs
        var query = [];

        // Loop through the data object
        for (var key in data) {
            if (Object.prototype.hasOwnProperty.call(data, key)) {
                // Encode each key and value, concatenate them into a string, and push them to the array
                query.push(encodeURIComponent(key) + "=" + encodeURIComponent(data[key]));
            }
        }
        // Join each item in the array with a `&` and return the resulting string
        return query.join("&");
    };

    /**
     * Append the UI API key to a URL, if there is one.
     *
     * @param {string} urlContext - URL.
     * @returns {string} URL with the API key.
     */
    var _addApiKeyIfNecessary = function (urlContext) {
        if (UI_API_KEY) {
            urlContext = urlContext + "?apikey=" + UI_API_KEY;
        }
        return urlContext;
    };

    /**
     * URL to download the SQLite database file.
     *
     * @returns {string} URL, with the API key when the UI uses one.
     */
    this.getDownloadDatabaseUrl = function () {
        return _addApiKeyIfNecessary("./plugin/" + this.pluginId + "/downloadDatabase");
    };

    /**
     * URL of a sample CSV file with every column.
     *
     * @returns {string} URL, with the API key when the UI uses one.
     */
    this.getSampleCSVUrl = function () {
        return _addApiKeyIfNecessary("./plugin/" + this.pluginId + "/sampleCSV");
    };

    /**
     * URL to download a database backup.
     *
     * @param {string} backupFileName - Backup file name.
     * @returns {string} URL, with the API key when the UI uses one.
     */
    this.getDatabaseBackupDownloadUrl = function (backupFileName) {
        return _addApiKeyIfNecessary(
            "./plugin/" +
                this.pluginId +
                "/downloadDatabaseBackup/" +
                encodeURIComponent(backupFileName)
        );
    };

    /**
     * URL to export a dump of the database.
     *
     * @returns {string} URL, with the API key when the UI uses one.
     */
    this.getDatabaseDumpExportUrl = function () {
        return _addApiKeyIfNecessary("./plugin/" + this.pluginId + "/exportDatabaseDump");
    };

    /**
     * URL to export the print jobs.
     *
     * @param {string} exportType - Export format, `CSV`.
     * @returns {string} URL, with the API key when the UI uses one.
     */
    this.getExportUrl = function (exportType) {
        return _addApiKeyIfNecessary(
            "./plugin/" + this.pluginId + "/exportPrintJobHistory/" + exportType
        );
    };

    /**
     * URL of a print job image.
     *
     * @param {string} snapshotFilename - Image name of the job.
     * @returns {string} URL, with the API key when the UI uses one.
     */
    this.getSnapshotUrl = function (snapshotFilename) {
        //http://localhost:5000/plugin/PrintJobHistory/printJobSnapshot/20191003-153311
        return _addApiKeyIfNecessary(
            "./plugin/" + this.pluginId + "/printJobSnapshot/" + snapshotFilename
        );
    };

    /**
     * URL of the report of one print job.
     *
     * @param {(number|string)} databaseId - Job id, or `sample`.
     * @returns {string} URL, with the API key when the UI uses one.
     */
    this.callCreateSingleReportUrl = function (databaseId) {
        //http://localhost:5000/plugin/PrintJobHistory/singlePrintJobReport/5
        return _addApiKeyIfNecessary(
            "./plugin/" + this.pluginId + "/singlePrintJobReport/" + databaseId
        );
    };

    /**
     * URL of the report of several print jobs.
     *
     * @param {(Object|string)} tableQuery - Table query, or `sample`.
     * @returns {string} URL, with the API key when the UI uses one.
     */
    this.callCreateMultiReportUrl = function (tableQuery) {
        var query = _buildRequestQuery(tableQuery);
        var urlToCall =
            this.baseUrl + "./plugin/" + this.pluginId + "/multiPrintJobReport?" + query;
        return _addApiKeyIfNecessary(urlToCall);
    };

    /**
     * URL to download a report template.
     *
     * @param {string} reportType - `single` or `multi`.
     * @returns {string} URL, with the API key when the UI uses one.
     */
    this.getPrintJobReportTemplateUrl = function (reportType) {
        //http://localhost:5000/plugin/PrintJobHistory/downloadSinglePrintJobReportTemplate
        return _addApiKeyIfNecessary(
            "./plugin/" + this.pluginId + "/downloadPrintJobReportTemplate/" + reportType
        );
    };

    /**
     * URL to upload a print job image.
     *
     * @param {string} snapshotFilename - Image name of the job.
     * @returns {string} URL, with the API key when the UI uses one.
     */
    this.uploadSnapshotUrl = function (snapshotFilename) {
        //http://localhost:5000/plugin/PrintJobHistory/printJobSnapshot/20191003-153311
        return _addApiKeyIfNecessary(
            "./plugin/" + this.pluginId + "/upload/snapshot/" + snapshotFilename
        );
    };

    /**
     * Loads one page of print jobs.
     *
     * @param {Object} tableQuery - Paging, sorting and filter of the table.
     * @param {function(Object)} responseHandler - Gets the answer.
     */
    this.callLoadPrintJobsByQuery = function (tableQuery, responseHandler) {
        var query = _buildRequestQuery(tableQuery);
        var urlToCall =
            this.baseUrl +
            "plugin/" +
            this.pluginId +
            "/loadPrintJobHistoryByQuery?" +
            query;
        $.ajax({
            //url: API_BASEURL + "plugin/"+PLUGIN_ID+"/loadPrintJobHistory",
            url: urlToCall,
            type: "GET"
        }).done(function (data) {
            responseHandler(data);
            //should be done by the server to make sure the server is informed countdownDialog.modal('hide');
            //countdownDialog.modal('hide');
            //countdownCircle = null;
        });
    };
    /**
     * Loads the print calendar of some days.
     *
     * @param {Object} params - mode (`jobs` or `days`), startDay and endDay (`YYYY-MM-DD`), instanceName.
     * @param {function(Object)} responseHandler - Gets the answer.
     * @param {Function} [errorHandler] - Called when the request fails.
     */
    this.callLoadPrintCalendar = function (params, responseHandler, errorHandler) {
        $.ajax({
            url:
                this.baseUrl +
                "plugin/" +
                this.pluginId +
                "/loadPrintCalendar?" +
                _buildRequestQuery(params),
            type: "GET"
        })
            .done(responseHandler)
            .fail(function (jqXHR) {
                if (errorHandler) {
                    errorHandler(jqXHR);
                }
            });
    };

    /**
     * Loads one whole print job, as the edit dialog needs it.
     *
     * @param {number} databaseId - Database id of the job.
     * @param {function(Object)} responseHandler - Gets the job.
     * @param {Function} [errorHandler] - Called when the request fails (404: the job is gone).
     */
    this.callLoadPrintJob = function (databaseId, responseHandler, errorHandler) {
        $.ajax({
            url:
                this.baseUrl +
                "plugin/" +
                this.pluginId +
                "/loadPrintJob/" +
                encodeURIComponent(databaseId),
            type: "GET"
        })
            .done(responseHandler)
            .fail(function (jqXHR) {
                if (errorHandler) {
                    errorHandler(jqXHR);
                }
            });
    };

    /**
     * Loads the statistics of the jobs matching the table query.
     *
     * @param {Object} tableQuery - Filter of the table.
     * @param {function(Object)} responseHandler - Gets the answer.
     */
    this.callLoadStatisticsByQuery = function (tableQuery, responseHandler) {
        var query = _buildRequestQuery(tableQuery);
        var urlToCall =
            this.baseUrl + "plugin/" + this.pluginId + "/loadStatisticByQuery?" + query;
        $.ajax({
            //url: API_BASEURL + "plugin/"+PLUGIN_ID+"/loadPrintJobHistory",
            url: urlToCall,
            type: "GET"
        }).done(function (data) {
            responseHandler(data);
            //should be done by the server to make sure the server is informed countdownDialog.modal('hide');
            //countdownDialog.modal('hide');
            //countdownCircle = null;
        });
    };

    /**
     * Loads the slicer settings of several jobs side by side.
     *
     * @param {string} selectedJobDatabaseIds - Job ids, comma separated.
     * @param {function(Object)} responseHandler - Gets the answer.
     */
    this.callCompareSlicerSettings = function (selectedJobDatabaseIds, responseHandler) {
        var urlToCall =
            this.baseUrl +
            "plugin/" +
            this.pluginId +
            "/compareSlicerSettings/?databaseIds=" +
            selectedJobDatabaseIds;
        $.ajax({
            url: urlToCall,
            type: "GET"
        }).done(function (data) {
            responseHandler(data);
            //should be done by the server to make sure the server is informed countdownDialog.modal('hide');
            //countdownDialog.modal('hide');
            //countdownCircle = null;
        });
    };

    /**
     * Deletes the database (a new, empty one is created).
     *
     * @param {function(Object)} responseHandler - Gets the answer.
     */
    this.callDeleteDatabase = function (responseHandler) {
        $.ajax({
            //url: API_BASEURL + "plugin/"+PLUGIN_ID+"/loadPrintJobHistory",
            url: this.baseUrl + "plugin/" + this.pluginId + "/deleteDatabase",
            type: "DELETE"
        }).done(function (data) {
            responseHandler(data);
            //should be done by the server to make sure the server is informed countdownDialog.modal('hide');
            //countdownDialog.modal('hide');
            //countdownCircle = null;
        });
    };

    /**
     * Tests the connection to an external database.
     *
     * @param {Object} databaseSettings - Connection settings.
     * @param {function(Object)} responseHandler - Gets the answer.
     * @param {function()} [errorHandler] - Called when the request fails.
     */
    this.callTestDatabaseConnection = function (
        databaseSettings,
        responseHandler,
        errorHandler
    ) {
        $.ajax({
            url: this.baseUrl + "plugin/" + this.pluginId + "/testDatabaseConnection",
            type: "PUT",
            dataType: "json",
            data: ko.toJSON(databaseSettings),
            contentType: "application/json; charset=UTF-8"
        })
            .done(function (data) {
                responseHandler(data);
            })
            .fail(function (jqXHR) {
                if (errorHandler) {
                    errorHandler(jqXHR);
                }
            });
    };

    /**
     * Loads scheme version and job counts of the databases.
     *
     * @param {function(Object)} responseHandler - Gets the answer.
     */
    this.callLoadDatabaseMetaData = function (responseHandler) {
        $.ajax({
            url: this.baseUrl + "plugin/" + this.pluginId + "/loadDatabaseMetaData",
            type: "GET"
        })
            .done(function (data) {
                responseHandler(data);
            })
            .fail(function (jqXHR) {
                // This runs on every page load, but the data behind it belongs to the settings
                // dialog and needs the SETTINGS permission. A user without it simply gets no
                // numbers there - that is expected, not an error worth shouting about.
                if (jqXHR.status != 403) {
                    console.warn(
                        "PrintJobHistoryExtended: could not load database metadata",
                        jqXHR.status
                    );
                }
            });
    };

    /**
     * Copies the local database into an external one.
     *
     * @param {Object} databaseSettings - Connection settings.
     * @param {function(Object)} responseHandler - Gets the answer.
     * @param {function()} [errorHandler] - Called when the request fails.
     */
    this.callCopyDatabase = function (databaseSettings, responseHandler, errorHandler) {
        $.ajax({
            url: this.baseUrl + "plugin/" + this.pluginId + "/copyDatabase",
            type: "POST",
            dataType: "json",
            data: ko.toJSON(databaseSettings),
            contentType: "application/json; charset=UTF-8"
        })
            .done(function (data) {
                responseHandler(data);
            })
            .fail(function (jqXHR) {
                if (errorHandler) {
                    errorHandler(jqXHR);
                }
            });
    };

    /**
     * Creates a backup of the local database without upgrading it.
     *
     * @param {function(Object)} responseHandler - Gets the answer.
     * @param {function()} [errorHandler] - Called when the request fails.
     */
    this.callCreateDatabaseBackup = function (responseHandler, errorHandler) {
        $.ajax({
            url: this.baseUrl + "plugin/" + this.pluginId + "/createDatabaseBackup",
            type: "PUT"
        })
            .done(function (data) {
                responseHandler(data);
            })
            .fail(function (jqXHR) {
                if (errorHandler) {
                    errorHandler(jqXHR);
                }
            });
    };

    /**
     * Upgrades the scheme of the database in use.
     *
     * @param {function(Object)} responseHandler - Gets the answer.
     * @param {function()} [errorHandler] - Called when the request fails.
     */
    this.callUpgradeDatabaseScheme = function (responseHandler, errorHandler) {
        $.ajax({
            url: this.baseUrl + "plugin/" + this.pluginId + "/upgradeDatabaseScheme",
            type: "PUT"
        })
            .done(function (data) {
                responseHandler(data);
            })
            .fail(function (jqXHR) {
                if (errorHandler) {
                    errorHandler(jqXHR);
                }
            });
    };

    /**
     * Loads the instance names stored in the database.
     *
     * @param {function(Object)} responseHandler - Gets the answer.
     * @param {function()} [errorHandler] - Called when the request fails.
     */
    this.callLoadKnownInstances = function (responseHandler, errorHandler) {
        $.ajax({
            url: this.baseUrl + "plugin/" + this.pluginId + "/loadKnownInstances",
            type: "GET"
        })
            .done(function (data) {
                responseHandler(data);
            })
            .fail(function () {
                if (errorHandler != undefined) {
                    errorHandler();
                }
            });
    };

    /**
     * Creates or updates a print job.
     *
     * @param {(number|string)} databaseId - Job id.
     * @param {Object} printJobItem - Job data.
     * @param {function(Object)} responseHandler - Gets the answer.
     */
    this.callStorePrintJob = function (databaseId, printJobItem, responseHandler) {
        var jsonPayload = ko.toJSON(printJobItem);

        $.ajax({
            //url: API_BASEURL + "plugin/"+PLUGIN_ID+"/loadPrintJobHistory",
            url:
                this.baseUrl + "plugin/" + this.pluginId + "/storePrintJob/" + databaseId,
            dataType: "json",
            contentType: "application/json; charset=UTF-8",
            data: jsonPayload,
            type: "PUT"
        }).done(function () {
            responseHandler();
        });
    };

    /**
     * Deletes a print job.
     *
     * @param {number} databaseId - Job id.
     * @param {function(Object)} responseHandler - Gets the answer.
     */
    this.callRemovePrintJob = function (databaseId, responseHandler) {
        $.ajax({
            //url: API_BASEURL + "plugin/"+PLUGIN_ID+"/loadPrintJobHistory",
            url:
                this.baseUrl +
                "plugin/" +
                this.pluginId +
                "/removePrintJob/" +
                databaseId,
            type: "DELETE"
        }).done(function () {
            responseHandler();
        });
    };

    /**
     * Asks whether the job's file can still be selected for printing.
     *
     * @param {number} databaseId - Job id.
     * @param {function(Object)} responseHandler - Gets the answer.
     * @param {function()} [errorHandler] - Called when the request fails.
     */
    this.callLoadPrintJobReprintable = function (
        databaseId,
        responseHandler,
        errorHandler
    ) {
        $.ajax({
            url:
                this.baseUrl +
                "plugin/" +
                this.pluginId +
                "/printJobReprintable/" +
                databaseId,
            type: "GET"
        })
            .done(function (data) {
                responseHandler(data);
            })
            .fail(function () {
                if (errorHandler != undefined) {
                    errorHandler();
                }
            });
    };

    /**
     * Selects the job's file for printing.
     * A failed selection answers with an error status, not with 200: the dialog closes on
     * success, so treating a failure as success would throw away unsaved edits.
     *
     * @param {number} databaseId - Job id.
     * @param {function(Object)} responseHandler - Gets the answer.
     * @param {function()} [errorHandler] - Called when the request fails.
     */
    this.callSelectPrintJobForPrinting = function (
        databaseId,
        responseHandler,
        errorHandler
    ) {
        $.ajax({
            //url: API_BASEURL + "plugin/"+PLUGIN_ID+"/loadPrintJobHistory",
            url:
                this.baseUrl +
                "plugin/" +
                this.pluginId +
                "/selectPrintJobForPrint/" +
                databaseId,
            type: "PUT"
        })
            .done(function () {
                responseHandler();
            })
            .fail(function (jqXHR) {
                if (errorHandler != undefined) {
                    errorHandler(jqXHR != undefined ? jqXHR.responseJSON : undefined);
                }
            });
    };

    /** Marks the message dialog as confirmed. */
    this.callConfirmMessageDialog = function () {
        $.ajax({
            url: this.baseUrl + "plugin/" + this.pluginId + "/confirmMessageDialog",
            type: "PUT"
        }).done(function () {
            //responseHandler(data)
        });
    };

    /** Marks the dialog shown after a print as seen, so it does not come back. */
    this.callConfirmPrintJobDialog = function () {
        $.ajax({
            url: this.baseUrl + "plugin/" + this.pluginId + "/confirmPrintJobDialog",
            type: "PUT"
        });
    };

    /** Turns the optional plugin check off. */
    this.callDeactivatePluginCheck = function () {
        $.ajax({
            url: this.baseUrl + "plugin/" + this.pluginId + "/deactivatePluginCheck",
            type: "PUT"
        }).done(function () {
            //responseHandler(data)
        });
    };

    /**
     * Resets a report template to the default.
     *
     * @param {string} reportType - `single` or `multi`.
     * @param {function(Object)} responseHandler - Gets the answer.
     */
    this.callResetPrintJobReportTemplate = function (reportType, responseHandler) {
        $.ajax({
            url:
                this.baseUrl +
                "plugin/" +
                this.pluginId +
                "/resetPrintJobReportTemplate/" +
                reportType,
            type: "PUT"
        }).done(function (data) {
            responseHandler(data);
        });
    };

    /**
     * Takes a webcam snapshot for a job now.
     *
     * @param {string} snapshotFilename - Image name of the job.
     * @param {function(Object)} responseHandler - Gets the answer.
     */
    this.callTakeSnapshot = function (snapshotFilename, responseHandler) {
        $.ajax({
            url:
                this.baseUrl +
                "plugin/" +
                this.pluginId +
                "/takeSnapshot/" +
                snapshotFilename,
            type: "PUT"
        }).always(function (data) {
            responseHandler(data);
        });
    };

    /**
     * Deletes the image of a job.
     *
     * @param {string} snapshotFilename - Image name of the job.
     * @param {function(Object)} responseHandler - Gets the answer.
     */
    this.callDeleteSnapshotImage = function (snapshotFilename, responseHandler) {
        $.ajax({
            url:
                this.baseUrl +
                "plugin/" +
                this.pluginId +
                "/deleteSnapshotImage/" +
                snapshotFilename,
            type: "DELETE"
        }).done(function (data) {
            responseHandler(data);
        });
    };

    /**
     * Tells the server the edit dialog shown after a print was closed.
     *
     * @param {function(Object)} responseHandler - Gets the answer.
     */
    this.callForceCloseEditDialog = function (responseHandler) {
        $.ajax({
            //url: API_BASEURL + "plugin/"+PLUGIN_ID+"/loadPrintJobHistory",
            url: this.baseUrl + "plugin/" + this.pluginId + "/forceCloseEditDialog",
            type: "PUT"
        }).done(function (data) {
            responseHandler(data);
            //should be done by the server to make sure the server is informed countdownDialog.modal('hide');
            //countdownDialog.modal('hide');
            //countdownCircle = null;
        });
    };
}
