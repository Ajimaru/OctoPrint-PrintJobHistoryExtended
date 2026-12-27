// Tests for the API client's URLs; run with `node --test tests/js/*.test.js`.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const FILE = path.join(
    __dirname,
    "../../octoprint_PrintJobHistoryExtended/static/js/PrintJobHistoryExtended-APIClient.js"
);

// OctoPrint puts the file into one bundle, so it exports nothing. The empty context
// also shows that the URLs need no global of OctoPrint's UI.
const context = vm.createContext({});
vm.runInContext(fs.readFileSync(FILE, "utf8"), context, {filename: FILE});
const client = new context.PrintJobHistoryExtendedAPIClient("Plugin", "/base/");

test("the URLs need no API key", () => {
    const urls = {
        "./plugin/Plugin/downloadDatabase": client.getDownloadDatabaseUrl(),
        "./plugin/Plugin/sampleCSV": client.getSampleCSVUrl(),
        "./plugin/Plugin/exportDatabaseDump": client.getDatabaseDumpExportUrl(),
        "./plugin/Plugin/exportPrintJobHistory/CSV": client.getExportUrl("CSV"),
        "./plugin/Plugin/printJobSnapshot/a.jpg": client.getSnapshotUrl("a.jpg"),
        "./plugin/Plugin/upload/snapshot/a.jpg": client.uploadSnapshotUrl("a.jpg"),
        "./plugin/Plugin/singlePrintJobReport/5": client.callCreateSingleReportUrl(5),
        "./plugin/Plugin/downloadPrintJobReportTemplate/multi":
            client.getPrintJobReportTemplateUrl("multi")
    };
    for (const [expected, url] of Object.entries(urls)) assert.equal(url, expected);
});

test("backup names and report filters are encoded", () => {
    assert.equal(
        client.getDatabaseBackupDownloadUrl("my backup.db"),
        "./plugin/Plugin/downloadDatabaseBackup/my%20backup.db"
    );
    assert.equal(
        client.callCreateMultiReportUrl({from: 0, name: "a b"}),
        "/base/./plugin/Plugin/multiPrintJobReport?from=0&name=a%20b"
    );
});

test("a backup is named after what it was made for", () => {
    assert.equal(
        client.getDatabaseBackupDownloadUrl("a.db", "import"),
        "./plugin/Plugin/downloadDatabaseBackup/a.db?purpose=import"
    );
    assert.equal(
        client.getDatabaseDumpExportUrl("upgrade"),
        "./plugin/Plugin/exportDatabaseDump?purpose=upgrade"
    );
});

test("the imports send the file and the mode", () => {
    const uploads = [];
    context.gettext = (text) => text;
    context.OctoPrint = {getRequestHeaders: (method) => ({for: method})};
    context.PrintJobHistoryExtendedTransfer = {
        upload: (url, file, fields, options) =>
            uploads.push([url, file, JSON.stringify(fields), options.headers.for])
    };
    client.callImportCSV("a.csv", "append");
    client.callImportDatabaseFile("a.db", "replace");
    client.callImportDatabaseDump("a.sql", "append");
    assert.deepEqual(uploads, [
        ["/base/plugin/Plugin/importCSV", "a.csv", '{"importCSVMode":"append"}', "POST"],
        [
            "/base/plugin/Plugin/importDatabaseFile",
            "a.db",
            '{"importMode":"replace"}',
            "POST"
        ],
        [
            "/base/plugin/Plugin/importDatabaseDump",
            "a.sql",
            '{"importMode":"append"}',
            "POST"
        ]
    ]);
});

test("deleting names the database and sends the settings of the dialog", () => {
    const requests = [];
    context.$ = {
        ajax: (options) => {
            requests.push(options);
            const request = {
                done: (handler) => (handler({metadata: {success: true}}), request),
                fail: () => request
            };
            return request;
        }
    };
    context.ko = {toJSON: JSON.stringify};
    const answers = [];

    client.callDeleteDatabase("external", {databaseName: "history"}, (data) =>
        answers.push(data)
    );

    assert.equal(requests[0].url, "/base/plugin/Plugin/deleteDatabase/external");
    assert.equal(requests[0].type, "POST");
    assert.deepEqual(JSON.parse(requests[0].data), {databaseName: "history"});
    assert.deepEqual(answers, [{metadata: {success: true}}]);
});

test("a failed request for the numbers of the databases reaches the caller", () => {
    context.$ = {
        ajax: () => {
            const request = {
                done: () => request,
                fail: (handler) => (handler({status: 500}), request)
            };
            return request;
        }
    };
    context.console = {warn: () => {}};
    const failures = [];

    client.callLoadDatabaseMetaData(
        () => assert.fail("there is no answer"),
        (request) => failures.push(request.status)
    );
    client.callDeleteDatabase(
        "internal",
        {},
        () => assert.fail("there is no answer"),
        (request) => failures.push(request.status)
    );

    assert.deepEqual(failures, [500, 500]);
});
