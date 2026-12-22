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
