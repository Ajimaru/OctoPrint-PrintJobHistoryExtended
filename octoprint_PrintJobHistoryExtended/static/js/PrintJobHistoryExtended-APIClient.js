function PrintJobHistoryExtendedAPIClient(pluginId, baseUrl) {
    "use strict";

    this.pluginId = pluginId;
    this.baseUrl = baseUrl;

    // see https://gomakethings.com/how-to-build-a-query-string-from-an-object-with-vanilla-js/
    var _buildRequestQuery = function (data) {
        // If the data is already a string, return it as-is
        if (typeof data === "string") return data;

        // Create a query array to hold the key/value pairs
        var query = [];

        // Loop through the data object
        for (var key in data) {
            if (data.hasOwnProperty(key)) {
                // Encode each key and value, concatenate them into a string, and push them to the array
                query.push(encodeURIComponent(key) + "=" + encodeURIComponent(data[key]));
            }
        }
        // Join each item in the array with a `&` and return the resulting string
        return query.join("&");
    };

    var _addApiKeyIfNecessary = function (urlContext) {
        if (UI_API_KEY) {
            urlContext = urlContext + "?apikey=" + UI_API_KEY;
        }
        return urlContext;
    };

    this.getDownloadDatabaseUrl = function (exportType) {
        return _addApiKeyIfNecessary("./plugin/" + this.pluginId + "/downloadDatabase");
    };

    this.getSampleCSVUrl = function () {
        return _addApiKeyIfNecessary("./plugin/" + this.pluginId + "/sampleCSV");
    };

    this.getDatabaseBackupDownloadUrl = function (backupFileName) {
        return _addApiKeyIfNecessary(
            "./plugin/" +
                this.pluginId +
                "/downloadDatabaseBackup/" +
                encodeURIComponent(backupFileName)
        );
    };

    this.getDatabaseDumpExportUrl = function () {
        return _addApiKeyIfNecessary("./plugin/" + this.pluginId + "/exportDatabaseDump");
    };

    this.getExportUrl = function (exportType) {
        return _addApiKeyIfNecessary(
            "./plugin/" + this.pluginId + "/exportPrintJobHistory/" + exportType
        );
    };

    this.getSnapshotUrl = function (snapshotFilename) {
        //http://localhost:5000/plugin/PrintJobHistory/printJobSnapshot/20191003-153311
        return _addApiKeyIfNecessary(
            "./plugin/" + this.pluginId + "/printJobSnapshot/" + snapshotFilename
        );
    };

    this.callCreateSingleReportUrl = function (databaseId) {
        //http://localhost:5000/plugin/PrintJobHistory/singlePrintJobReport/5
        return _addApiKeyIfNecessary(
            "./plugin/" + this.pluginId + "/singlePrintJobReport/" + databaseId
        );
    };

    this.callCreateMultiReportUrl = function (tableQuery) {
        var query = _buildRequestQuery(tableQuery);
        var urlToCall =
            this.baseUrl + "./plugin/" + this.pluginId + "/multiPrintJobReport?" + query;
        return _addApiKeyIfNecessary(urlToCall);
    };

    this.getMultiReportUrl = function (databaseId) {
        //http://localhost:5000/plugin/PrintJobHistory/multiPrintJobReport/5
        return _addApiKeyIfNecessary(
            "./plugin/" + this.pluginId + "/multiPrintJobReport/" + databaseId
        );
    };

    this.getPrintJobReportTemplateUrl = function (reportType) {
        //http://localhost:5000/plugin/PrintJobHistory/downloadSinglePrintJobReportTemplate
        return _addApiKeyIfNecessary(
            "./plugin/" + this.pluginId + "/downloadPrintJobReportTemplate/" + reportType
        );
    };

    this.uploadSnapshotUrl = function (snapshotFilename) {
        //http://localhost:5000/plugin/PrintJobHistory/printJobSnapshot/20191003-153311
        return _addApiKeyIfNecessary(
            "./plugin/" + this.pluginId + "/upload/snapshot/" + snapshotFilename
        );
    };

    // load FILTERED/SORTED PrintJob-Items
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
    // load STATISTICS PrintJob-Items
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

    // load COMPARE SlicerSettigs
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

    // remove PrintJob-Item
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
        }).done(function (data) {
            responseHandler();
        });
    };

    // remove PrintJob-Item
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
        }).done(function (data) {
            responseHandler();
        });
    };

    // is the file of this PrintJob-Item still there to be selected?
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

    // select PrintJob-Item for printing
    // A failed selection answers with an error status, not with 200: the dialog closes on
    // success, so treating a failure as success would throw away unsaved edits.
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
            .done(function (data) {
                responseHandler();
            })
            .fail(function (jqXHR) {
                if (errorHandler != undefined) {
                    errorHandler(jqXHR != undefined ? jqXHR.responseJSON : undefined);
                }
            });
    };

    // confirm the message dialog
    this.callConfirmMessageDialog = function () {
        $.ajax({
            url: this.baseUrl + "plugin/" + this.pluginId + "/confirmMessageDialog",
            type: "PUT"
        }).done(function (data) {
            //responseHandler(data)
        });
    };

    // deactivate the Plugin/Check
    this.callDeactivatePluginCheck = function () {
        $.ajax({
            url: this.baseUrl + "plugin/" + this.pluginId + "/deactivatePluginCheck",
            type: "PUT"
        }).done(function (data) {
            //responseHandler(data)
        });
    };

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

    // delete snapshotImage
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
