// Tests for the table settings kept in the browser; run with `node --test tests/js/*.test.js`.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const FILE = path.join(
    __dirname,
    "../../octoprint_PrintJobHistoryExtended/static/js/PrintJobHistoryExtended-BrowserStore.js"
);
const COLUMNS = [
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

/** As much of a Knockout observable as is used here. */
function observable(value) {
    const subscribers = [];
    const access = function (...args) {
        if (args.length === 0) {
            return value;
        }
        value = args[0];
        subscribers.forEach((subscriber) => subscriber(value));
    };
    access.subscribe = (subscriber) => subscribers.push(subscriber);
    return access;
}

/** A browser store; like the real one it turns every value into text. */
function createStore(values) {
    return new Proxy(Object.assign({}, values), {
        set(target, key, value) {
            target[key] = String(value);
            return true;
        }
    });
}

/** Open the page with these values in the browser store. */
function openPage(values, hasStorage = true) {
    const localStorage = createStore(values);
    const context = vm.createContext({
        localStorage,
        Modernizr: {localstorage: hasStorage}
    });
    vm.runInContext(fs.readFileSync(FILE, "utf8"), context, {filename: FILE});
    const tableHelper = {selectedPageSize: observable(25)};
    const columns = {};
    COLUMNS.forEach((name) => {
        columns[name] = observable(true);
    });
    context.printJobHistoryExtendedKeepInBrowser(tableHelper, columns);
    return {localStorage, tableHelper, columns};
}

test("the first visit keeps the defaults", () => {
    const {localStorage, tableHelper, columns} = openPage({});

    const expected = {"pjhe.table.selectedPageSize": "25"};
    COLUMNS.forEach((name) => {
        expected["pjhe.table.visible." + name] = "true";
        assert.equal(columns[name](), true);
    });
    assert.deepEqual({...localStorage}, expected);
    assert.equal(tableHelper.selectedPageSize(), 25);
});

test("what was chosen before is used", () => {
    const {tableHelper, columns} = openPage({
        "pjhe.table.selectedPageSize": "all",
        "pjhe.table.visible.user": "false",
        "pjhe.table.visible.file": "true"
    });

    assert.equal(tableHelper.selectedPageSize(), "all");
    assert.equal(columns.user(), false);
    assert.equal(columns.file(), true);
    assert.equal(columns.image(), true);
});

test("a change is kept for the next visit", () => {
    const first = openPage({});
    first.tableHelper.selectedPageSize(50);
    first.columns.costs(false);

    const second = openPage({...first.localStorage});

    assert.equal(second.tableHelper.selectedPageSize(), "50");
    assert.equal(second.columns.costs(), false);
    assert.equal(second.columns.note(), true);
});

test("the settings of the original plugin on the same address are left alone", () => {
    const {localStorage, columns} = openPage({"pjh.table.visible.user": "false"});

    assert.equal(columns.user(), true);
    assert.equal(localStorage["pjh.table.visible.user"], "false");
});

test("a browser without a store shows everything", () => {
    const {localStorage, tableHelper, columns} = openPage({}, false);

    assert.deepEqual({...localStorage}, {});
    assert.equal(tableHelper.selectedPageSize(), 25);
    columns.user(false);
    assert.deepEqual({...localStorage}, {});
});
