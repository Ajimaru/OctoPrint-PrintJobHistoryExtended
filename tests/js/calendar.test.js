// Tests for the print calendar helpers; run with `node --test tests/js/*.test.js`.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const calendar = require(
    path.join(
        __dirname,
        "../../octoprint_PrintJobHistoryExtended/static/js/PrintJobHistoryExtended-Calendar.js"
    )
);

test("day keys are local dates and convert to the table's date format", () => {
    assert.equal(calendar.dayKey(new Date(2026, 0, 5, 23, 59)), "2026-01-05");
    assert.equal(calendar.dayKey(calendar.keyDate("2026-12-04")), "2026-12-04");
    assert.equal(calendar.tableDate("2026-12-04"), "04.12.2026");
});

test("the week starts on the language's first day, Monday when unknown", () => {
    assert.equal(calendar.firstDayOfWeek(0), 0);
    assert.equal(calendar.firstDayOfWeek(1), 1);
    assert.equal(calendar.firstDayOfWeek(undefined), 1);
    assert.equal(calendar.firstDayOfWeek(7), 1);
    assert.deepEqual(
        calendar.rotateWeekdays(["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"], 1),
        ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
    );
});

test("a month is shown in whole weeks from the chosen first day", () => {
    const today = new Date(2026, 11, 8, 10, 0);
    const weeks = calendar.monthWeeks(2026, 11, 1, today);
    assert.equal(weeks.length, 5);
    assert.equal(weeks[0][0].key, "2026-11-30");
    assert.equal(weeks[0][0].inMonth, false);
    assert.equal(weeks[0][1].key, "2026-12-01");
    assert.equal(weeks[1][1].isToday, true);
    assert.equal(weeks[4][6].key, "2027-01-03");
    assert.deepEqual(calendar.weeksRange(weeks), {
        startDay: "2026-11-30",
        endDay: "2027-01-03"
    });

    const sunday = calendar.monthWeeks(2026, 11, 0, today);
    assert.equal(sunday[0][0].key, "2026-11-29");
    // March 2026 starts on a Sunday: six rows with Monday first
    assert.equal(calendar.monthWeeks(2026, 2, 1, today).length, 6);
    // February 2026 starts on a Sunday and has 28 days: four rows with Sunday first
    assert.equal(calendar.monthWeeks(2026, 1, 0, today).length, 4);
});

test("weeks cross a daylight saving change without losing or doubling a day", () => {
    const keys = calendar
        .monthWeeks(2026, 2, 1, null)
        .flat()
        .map((day) => day.key);
    assert.equal(new Set(keys).size, keys.length);
    assert.ok(keys.includes("2026-03-29"));
    assert.ok(keys.includes("2026-03-30"));
});

test("the year view has twelve months with leading blanks and knows today", () => {
    const months = calendar.yearMonths(2026, 1, new Date(2026, 11, 8, 10, 0));
    assert.equal(months.length, 12);
    // 1 January 2026 is a Thursday: three blanks before it with Monday first
    assert.equal(months[0].cells.filter((cell) => cell.blank).length, 3);
    assert.equal(months[0].cells[3].key, "2026-01-01");
    const december = months[11].cells.filter((cell) => !cell.blank);
    assert.equal(december.length, 31);
    assert.equal(december[7].isToday, true);
    assert.equal(december[7].isFuture, false);
    assert.equal(december[8].isFuture, true);
    assert.equal(december[6].isFuture, false);
});

test("shades follow the number of prints", () => {
    assert.deepEqual(
        [0, 1, 2, 3, 4, 5, 6, 20].map(calendar.heatLevel),
        [0, 1, 2, 2, 3, 3, 4, 4]
    );
    assert.equal(calendar.heatLevel(undefined), 0);
});

test("chip labels drop folders and g-code extensions", () => {
    assert.equal(calendar.fileLabel("3DBenchy_PLA.gcode.3mf"), "3DBenchy_PLA");
    assert.equal(calendar.fileLabel("parts/lid_v3.GCODE"), "lid_v3");
    assert.equal(calendar.fileLabel("box.gco"), "box");
    assert.equal(calendar.fileLabel("plate.3mf"), "plate");
    assert.equal(calendar.fileLabel("notes.txt"), "notes.txt");
    assert.equal(calendar.fileLabel(".gcode"), ".gcode");
    assert.equal(calendar.fileLabel(null), "");
});

test("a day shows three chips and counts the rest", () => {
    const jobs = [1, 2, 3, 4, 5].map((id) => ({databaseId: id, day: "2026-12-04"}));
    const byDay = calendar.jobsByDay(jobs.concat([{databaseId: 6, day: "2026-12-05"}]));
    assert.deepEqual(Object.keys(byDay), ["2026-12-04", "2026-12-05"]);
    const chips = calendar.dayChips(byDay["2026-12-04"]);
    assert.deepEqual(
        chips.chips.map((job) => job.databaseId),
        [1, 2, 3]
    );
    assert.equal(chips.more, 2);
    assert.equal(calendar.dayChips(byDay["2026-12-05"]).more, 0);
    assert.equal(calendar.dayChips(undefined).more, 0);
});

test("a month adds up only its own days", () => {
    const day = (count, success, failed, canceled, duration, weight) => ({
        count,
        success,
        failed,
        canceled,
        duration,
        weight
    });
    const days = {
        "2026-11-30": day(1, 1, 0, 0, 2880, 20),
        "2026-12-01": day(2, 2, 0, 0, 3360, 40),
        "2026-12-04": day(5, 4, 0, 1, 25800, 172),
        "2026-12-08": day(2, 1, 1, 0, 6480, 30),
        "2027-01-02": day(3, 3, 0, 0, 100, 1)
    };
    assert.deepEqual(calendar.monthTotals(days, 2026, 11), {
        count: 9,
        success: 7,
        failed: 1,
        canceled: 1,
        duration: 35640,
        weight: 242,
        activeDays: 3
    });
    assert.equal(calendar.monthTotals(days, 2026, 0).count, 0);
    assert.equal(calendar.monthTotals(undefined, 2026, 0).activeDays, 0);
});

test("figures are formatted for the summary line", () => {
    assert.equal(calendar.successRate({count: 12, success: 9}), 75);
    assert.equal(calendar.successRate({count: 0, success: 0}), null);
    assert.equal(calendar.durationText(1560), "26 min");
    assert.equal(calendar.durationText(3840), "1 h 04 min");
    assert.equal(calendar.durationText(66960), "18 h 36 min");
    assert.equal(calendar.weightText(172.4, "en"), "172 g");
    assert.equal(calendar.weightText(1184, "en"), "1.18 kg");
    assert.equal(calendar.weightText(1184, "de"), "1,18 kg");
});
