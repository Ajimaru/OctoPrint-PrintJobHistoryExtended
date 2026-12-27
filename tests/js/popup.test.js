// Tests for the notifications of the plugin; run with `node --test tests/js/*.test.js`.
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
const context = vm.createContext({$: () => {}});
vm.runInContext(fs.readFileSync(FILE, "utf8"), context, {filename: FILE});

const popUp = (...args) => context.printJobHistoryExtendedPopUpOptions(...args);

test("a file name in a notification is text, not HTML", () => {
    const message = "Could not update '<img src=x onerror=alert(1)>.gcode'";
    const options = popUp("error", "<b>Database</b>", message);

    // PNotify puts both into the page as HTML unless it is told to escape them.
    assert.equal(options.title_escape, true);
    assert.equal(options.text_escape, true);
    assert.equal(options.title, "PJH:ERROR: <b>Database</b>");
    assert.equal(options.text, message);
});

test("a notification stays unless it says otherwise", () => {
    assert.equal(popUp("notice", "Title", "Text").hide, false);
    assert.equal(popUp("notice", "Title", "Text", true).hide, true);
    assert.equal(popUp("notice", "Title", "Text").type, "notice");
});

test("the same notification has the same class, which is a valid one", () => {
    const first = popUp("error", "Title", "It's <gone>").addclass;

    assert.equal(first, popUp("error", "Title", "It's <gone>").addclass);
    assert.notEqual(first, popUp("error", "Title", "Something else").addclass);
    assert.match(first, /^[a-z0-9-]+$/i);
});
