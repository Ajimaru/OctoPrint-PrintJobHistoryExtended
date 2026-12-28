// Tests for the notification about a pending scheme upgrade; run with
// `node --test tests/js/*.test.js`.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const FILE = path.join(
    __dirname,
    "../../octoprint_PrintJobHistoryExtended/static/js/PrintJobHistoryExtended-SchemeNotice.js"
);

/** As much of a Knockout observable as is used here. */
function observable(value) {
    const subscribers = [];
    const access = function (...args) {
        if (args.length === 0) {
            return value;
        }
        if (value !== args[0]) {
            value = args[0];
            subscribers.forEach((subscriber) => subscriber(value));
        }
    };
    access.subscribe = (subscriber) => subscribers.push(subscriber);
    return access;
}

/** Run the file with a fake PNotify; returns the notifications and a counter of opened tabs. */
function start(isUpgradeNeeded) {
    const page = {notices: [], storageOpened: 0};

    /** A notification that is open until it is removed. */
    function PNotify(options) {
        this.options = options;
        this.isOpen = true;
        this.get = () => ({
            on: (event, selector, handler) => {
                assert.deepEqual([event, selector], ["click", "a"]);
                this.clickLink = handler;
            }
        });
        this.remove = () => {
            assert.equal(this.isOpen, true, "removed twice");
            this.isOpen = false;
            options.after_close();
        };
        page.notices.push(this);
    }

    const context = vm.createContext({PNotify, gettext: (text) => text});
    vm.runInContext(fs.readFileSync(FILE, "utf8"), context, {filename: FILE});
    context.printJobHistoryExtendedSchemeNotice(isUpgradeNeeded, () => {
        page.storageOpened += 1;
    });
    return page;
}

test("nothing is shown while the scheme is current", () => {
    assert.equal(start(observable(false)).notices.length, 0);
});

test("a yellow notification stays until the upgrade is done", () => {
    const needed = observable(false);
    const page = start(needed);
    needed(true);

    assert.equal(page.notices.length, 1);
    const [notice] = page.notices;
    // "notice" is the yellow one
    assert.equal(notice.options.type, "notice");
    assert.equal(notice.options.hide, false);
    assert.equal(notice.isOpen, true);

    needed(false);
    assert.equal(notice.isOpen, false);
});

test("a pending upgrade that is known already is shown at once", () => {
    assert.equal(start(observable(true)).notices.length, 1);
});

test("the link opens the Storage tab and does not leave the page", () => {
    const page = start(observable(true));
    const [notice] = page.notices;
    assert.match(notice.options.text, /<a href="#">[^<]+<\/a>/);

    assert.equal(notice.clickLink(), false);
    assert.equal(page.storageOpened, 1);
    assert.equal(notice.isOpen, true);
});

test("once closed by hand it stays closed, and the upgrade does not mind", () => {
    const needed = observable(true);
    const page = start(needed);
    page.notices[0].remove();

    needed(true);
    assert.equal(page.notices.length, 1);
    needed(false);
    needed(true);
    assert.equal(page.notices.length, 2);
});
