// Tests for undoing the migration; run with `node --test tests/js/*.test.js`.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const FILE = path.join(
    __dirname,
    "../../octoprint_PrintJobHistoryExtended/static/js/PrintJobHistoryExtended-LegacyMigration.js"
);

/** A migration view model; `answer` is what the user says when asked. */
function make(answer) {
    const asked = [];
    const requests = [];
    const request = {done: () => request, fail: () => request, always: () => request};
    const observable = (value) =>
        function (next) {
            if (arguments.length) value = next;
            return value;
        };
    const context = vm.createContext({
        ko: {observable: observable, observableArray: observable},
        $: {ajax: (options) => (requests.push(options.url), request)},
        gettext: (text) => text,
        confirm: (text) => (asked.push(text), answer)
    });
    vm.runInContext(fs.readFileSync(FILE, "utf8"), context, {filename: FILE});
    const migration = new context.PrintJobHistoryExtendedLegacyMigration();
    migration.init("Plugin");
    return {migration, asked, requests};
}

test("undoing the data migration names what is lost and can be called off", () => {
    const {migration, asked, requests} = make(false);
    migration.undo("database");
    assert.match(asked[0], /recorded since the migration are lost/);
    assert.deepEqual(requests, []);
    assert.equal(migration.inProgress(), false);
});

test("the data migration is undone once confirmed", () => {
    const {migration, requests} = make(true);
    migration.undo("database");
    assert.deepEqual(requests, ["./plugin/Plugin/undoLegacyMigration/database"]);
});

test("undoing the settings migration loses no print jobs and asks nothing", () => {
    const {migration, asked, requests} = make(false);
    migration.undo("settings");
    assert.deepEqual(asked, []);
    assert.deepEqual(requests, ["./plugin/Plugin/undoLegacyMigration/settings"]);
});
