// Tests for picking the printer's smart plug; run with `node --test tests/js/*.test.js`.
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

/** Just enough of Knockout for a computed that reads and writes observables. */
const observable =
    (value) =>
    (...args) => {
        if (args.length) value = args[0];
        return value;
    };
const ko = {
    pureComputed:
        ({read, write}) =>
        (...args) =>
            args.length ? write(...args) : read()
};
const context = vm.createContext({$: () => {}, ko});
vm.runInContext(fs.readFileSync(FILE, "utf8"), context, {filename: FILE});

const PLUGS = [
    {key: "192.0.2.10:1", ip: "192.0.2.10", idx: "1"},
    {key: "192.0.2.20:2", ip: "192.0.2.20", idx: "2"},
    {key: "192.0.2.20:3", ip: "192.0.2.20", idx: "3"}
];

/** The stored settings and the selection made from them. */
const select = (ip, idx, plugs = PLUGS) => {
    const settings = {tasmotaPlugIp: observable(ip), tasmotaPlugIdx: observable(idx)};
    const selection = context.printJobHistoryExtendedPlugSelection(
        () => settings,
        observable(plugs)
    );
    const stored = () => [settings.tasmotaPlugIp(), settings.tasmotaPlugIdx()];
    return {selection, stored};
};

test("picking a plug stores its address and its channel", () => {
    const {selection, stored} = select("", "");

    selection("192.0.2.20:3");

    assert.deepEqual(stored(), ["192.0.2.20", "3"]);
    assert.equal(selection(), "192.0.2.20:3");
});

test("picking None clears both", () => {
    const {selection, stored} = select("192.0.2.10", "1");

    selection(undefined);

    // Not undefined: OctoPrint would leave it out of the request and keep the old value.
    assert.deepEqual(stored(), ["", ""]);
    assert.equal(selection(), undefined);
});

test("a selection without a channel shows the first plug at that address", () => {
    assert.equal(select("192.0.2.20", "").selection(), "192.0.2.20:2");
});

test("the stored plug survives until the list arrives", () => {
    assert.equal(select("192.0.2.20", "3", []).selection(), "192.0.2.20:3");
});
