// Tests for the reason of a failed database connection as the Storage tab shows it; run with
// `node --test tests/js/*.test.js`.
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
const GERMAN = {
    "Connection failed: %(error)s": "Verbindung fehlgeschlagen: %(error)s",
    "The name of the database is missing.": "Der Name der Datenbank fehlt."
};

// OctoPrint puts the file into one bundle, so it exports nothing. The view model is only
// made once the page is ready, which never happens here.
const context = vm.createContext({
    $: () => {},
    gettext: (text) => GERMAN[text] || text,
    _: {
        sprintf: (text, values) =>
            text.replace(/%\((\w+)\)s/g, (match, key) => values[key])
    }
});
vm.runInContext(fs.readFileSync(FILE, "utf8"), context, {filename: FILE});

test("a reason of the server is shown in the language of the browser", () => {
    assert.equal(
        context.printJobHistoryExtendedConnectionError(
            "The name of the database is missing."
        ),
        "Verbindung fehlgeschlagen: Der Name der Datenbank fehlt."
    );
});

test("a reason without a translation is shown as it is", () => {
    assert.equal(
        context.printJobHistoryExtendedConnectionError("Something new."),
        "Verbindung fehlgeschlagen: Something new."
    );
});

test("a missing reason does not break the message", () => {
    assert.equal(
        context.printJobHistoryExtendedConnectionError(null),
        "Verbindung fehlgeschlagen: "
    );
});
