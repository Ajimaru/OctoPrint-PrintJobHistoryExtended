// Tests for the result text of an import; run with `node --test tests/js/*.test.js`.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const FILE = path.join(
    __dirname,
    "../../octoprint_PrintJobHistoryExtended/static/js/PrintJobHistoryExtended-ImportDialog.js"
);

const observable = () => {
    let value;
    return (...next) => {
        if (next.length) [value] = next;
        return value;
    };
};
const context = vm.createContext({
    ko: {observable},
    gettext: (text) => text,
    _: {
        sprintf: (text, values) =>
            text.replace(/%\((\w+)\)s/g, (match, name) => values[name])
    }
});
vm.runInContext(fs.readFileSync(FILE, "utf8"), context, {filename: FILE});
const dialog = new context.PrintJobHistoryExtendedImportDialog();

const counts = (imported, existing, others) => ({
    importedPrintJobCount: imported,
    skippedExistingCount: existing,
    skippedOtherInstanceCount: others
});

test("the result names the mode and what was skipped", () => {
    assert.equal(
        dialog.resultText(counts(3, 0, 0), "append"),
        "3 print job(s) were added."
    );
    assert.equal(
        dialog.resultText(counts(3, 2, 0), "append"),
        "3 print job(s) were added. 2 were already there."
    );
    assert.equal(
        dialog.resultText(counts(3, 0, 4), "replace"),
        "The print jobs were replaced by 3 print job(s) of the file. 4 of other printers were left out."
    );
});

test("the dialog shows the result and the errors of a CSV import", () => {
    const status = {
        importStatus: "finished",
        importMode: "append",
        errorCollection: [],
        ...counts(2, 0, 0)
    };
    dialog.updateText(status);
    assert.equal(dialog.successMessages(), "2 print job(s) were added.");
    assert.equal(dialog.importInProgress(), false);

    dialog.updateText({
        ...status,
        ...counts(0, 0, 0),
        errorCollection: ["[2] a", "[3] b"]
    });
    assert.equal(dialog.successMessages(), "No print jobs were imported.");
    assert.equal(dialog.errorMessages(), "[2] a\n[3] b");
});
