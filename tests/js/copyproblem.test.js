// Tests for the reason why the local print jobs cannot be copied into the external
// database; run with `node --test tests/js/*.test.js`.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const FILE = path.join(
    __dirname,
    "../../octoprint_PrintJobHistoryExtended/static/js/PrintJobHistoryExtended.js"
);

// OctoPrint puts the file into one bundle, so it exports nothing. The view model is only
// made once the page is ready, which never happens here.
const context = vm.createContext({
    $: () => {},
    gettext: (text) => text,
    _: {
        sprintf: (text, values) =>
            text.replace(/%\((\w+)\)s/g, (match, key) => values[key])
    }
});
vm.runInContext(fs.readFileSync(FILE, "utf8"), context, {filename: FILE});

/** The reason for two databases with a current scheme and these differences. */
function reason(numbers) {
    return context.printJobHistoryExtendedCopyProblem(
        Object.assign(
            {
                localJobs: 3,
                localScheme: 12,
                pluginScheme: 12,
                externalScheme: 12,
                ownExternalJobs: 0,
                instanceName: "Workshop",
                externalInUse: false
            },
            numbers
        )
    );
}

test("local jobs can be copied next to those of other instances", () => {
    assert.equal(reason({}), "");
});

test("a database without the tables of the plugin has no jobs", () => {
    assert.equal(reason({externalScheme: "-", ownExternalJobs: "-"}), "");
});

test("jobs of the own name in the external database are named as the reason", () => {
    assert.match(
        reason({ownExternalJobs: 2}),
        /already holds print jobs of Workshop.* another OctoPrint, enter a different name/
    );
});

test("in the database in use they are from this OctoPrint", () => {
    const text = reason({ownExternalJobs: 2, externalInUse: true});
    assert.match(text, /already holds print jobs of Workshop/);
    assert.doesNotMatch(text, /different name/);
});

test("without local jobs there is nothing to copy", () => {
    for (const localJobs of [0, "-", undefined]) {
        assert.match(reason({localJobs}), /no local print jobs/);
    }
});

test("a local database that cannot be read is not called empty", () => {
    const unreadable = {
        localError: "Could not read the local database.",
        localJobs: "-",
        localScheme: "-"
    };
    assert.match(reason(unreadable), /could not be read/);
    assert.match(
        reason(Object.assign({ownExternalJobs: 246}, unreadable)),
        /could not be read/
    );
});

test("a local database with another scheme cannot be copied", () => {
    assert.match(reason({localScheme: 11}), /older scheme/);
    assert.match(reason({localScheme: 13}), /newer scheme/);
});

test("an external database with another scheme takes no jobs", () => {
    for (const externalScheme of [11, 13]) {
        assert.match(
            reason({externalScheme, ownExternalJobs: "-"}),
            /only be copied into scheme version 12/
        );
    }
});

test("what is wrong with the local database comes first", () => {
    // Otherwise the external jobs would be deleted for a copy that is not possible.
    assert.match(reason({localJobs: 0, ownExternalJobs: 2}), /no local print jobs/);
    assert.match(reason({localScheme: 11, ownExternalJobs: 2}), /older scheme/);
});
