/**
 * The "Calendar" sub-tab: month and year view of the print history and the dialog
 * listing the prints of one day.
 *
 * Author: Ajimaru
 * License: AGPLv3
 */

/**
 * State and actions of the calendar, bound below the plugin's view model as `calendar`.
 *
 * @constructor
 * @param {Object} options - What the calendar needs from the plugin's view model.
 * @param {Object} options.apiClient - The plugin's API client.
 * @param {Function} options.instanceName - Observable with the instance filter (`all` or a name).
 * @param {Function} options.changeInstance - Sets the instance filter for table and calendar.
 * @param {Function} options.knownInstanceNames - Observable array of the instances in the database.
 * @param {function(number, Function)} options.openJob - Opens a job's dialog, then calls back once it is closed.
 * @param {function(string)} options.showDayInJobList - Shows one day ("YYYY-MM-DD") in the job table.
 * @param {string} options.dayDialogSelector - Selector of the day dialog.
 */
// eslint-disable-next-line no-unused-vars -- used by the plugin's other JS files
function PrintJobHistoryExtendedCalendarView(options) {
    "use strict";

    var self = this;
    var C = window.PrintJobHistoryExtendedCalendar;
    var STATUS_ICONS = {
        success: "fa-check",
        failed: "fa-times",
        canceled: "fa-ban"
    };

    var now = new Date();
    self.view = ko.observable("month");
    self.year = ko.observable(now.getFullYear());
    self.month = ko.observable(now.getMonth());
    self.today = ko.observable(now);
    self.monthData = ko.observable(null);
    self.yearData = ko.observable(null);
    self.isLoading = ko.observable(false);
    // Only loads while the sub-tab is on screen; set by the tab events.
    self.isShown = false;

    var requestCounter = 0;

    /**
     * Return the first day of the week of the current locale.
     *
     * @returns {number} Weekday index.
     */
    function firstDay() {
        return C.firstDayOfWeek(moment.localeData().firstDayOfWeek());
    }

    /**
     * Return the translated text of a print status.
     *
     * @param {string} status - Print status.
     * @returns {string} Status text.
     */
    function statusText(status) {
        if (status === "success") {
            return gettext("successful");
        }
        return status === "canceled" ? gettext("canceled") : gettext("failed");
    }

    /**
     * Return the long title of a calendar day.
     *
     * @param {string} key - Day key.
     * @returns {string} Title such as "Monday, June 1, 2026".
     */
    function dayTitle(key) {
        return moment(C.keyDate(key)).format("dddd, LL");
    }

    /**
     * Return the translated number of prints.
     *
     * @param {number} count - Number of prints.
     * @returns {string} Text such as "3 prints".
     */
    function printsText(count) {
        return _.sprintf(ngettext("%(count)d print", "%(count)d prints", count), {
            count: count
        });
    }

    /** The figures of the summary line: a bold value and the text after it. */
    function summaryItems(total, failedTogether) {
        var items = [
            {value: total.count, label: ngettext("print", "prints", total.count)}
        ];
        var rate = C.successRate(total);
        items.push({
            value: total.success,
            label: gettext("successful") + (rate === null ? "" : " (" + rate + " %)")
        });
        if (failedTogether) {
            items.push({
                value: total.failed + total.canceled,
                label: gettext("failed or canceled")
            });
            items.push({value: total.activeDays, label: gettext("days with prints")});
        } else {
            items.push({value: total.failed, label: gettext("failed")});
            items.push({value: total.canceled, label: gettext("canceled")});
            items.push({
                value: C.durationText(total.duration),
                label: gettext("print time")
            });
            items.push({
                value: C.weightText(total.weight, LOCALE),
                label: gettext("filament")
            });
        }
        return items;
    }

    /**
     * Build the calendar chip of a print job.
     *
     * @param {Object} job - Print job of the calendar data.
     * @returns {Object} Chip data.
     */
    function chip(job) {
        return {
            databaseId: job.databaseId,
            css: "pjhe-calendar-chip pjhe-calendar-" + job.status,
            icon: "fa " + STATUS_ICONS[job.status],
            label: C.fileLabel(job.fileName),
            tip: _.sprintf(
                gettext(
                    "%(file)s: %(status)s, %(start)s to %(end)s, %(duration)s, %(instance)s"
                ),
                {
                    file: job.fileName,
                    status: statusText(job.status),
                    start: job.start || "?",
                    end: job.end || "?",
                    duration: C.durationText(job.duration),
                    instance: job.instanceName || "-"
                }
            )
        };
    }

    // ~~ month view

    self.title = ko.pureComputed(function () {
        if (self.view() === "year") {
            return String(self.year());
        }
        return moment([self.year(), self.month(), 1]).format("MMMM YYYY");
    });

    self.weekdays = ko.pureComputed(function () {
        return C.rotateWeekdays(moment.weekdaysShort(), firstDay());
    });

    self.weekdaysMin = ko.pureComputed(function () {
        return C.rotateWeekdays(moment.weekdaysMin(), firstDay());
    });

    self.days = ko.pureComputed(function () {
        var data = self.monthData();
        var byDay = C.jobsByDay(data ? data.jobs : []);
        var result = [];
        C.monthWeeks(self.year(), self.month(), firstDay(), self.today()).forEach(
            function (week) {
                week.forEach(function (day) {
                    var jobs = byDay[day.key] || [];
                    var shown = C.dayChips(jobs);
                    result.push({
                        key: day.key,
                        day: day.day,
                        css:
                            "pjhe-calendar-day" +
                            (day.inMonth ? "" : " pjhe-calendar-out") +
                            (day.isToday ? " pjhe-calendar-today" : ""),
                        hasJobs: jobs.length > 0,
                        dayLabel: _.sprintf(gettext("Show the prints of %(day)s"), {
                            day: dayTitle(day.key)
                        }),
                        chips: shown.chips.map(chip),
                        more: shown.more,
                        moreText: _.sprintf(gettext("+%(count)d more"), {
                            count: shown.more
                        })
                    });
                });
            }
        );
        return result;
    });

    self.monthSummary = ko.pureComputed(function () {
        var data = self.monthData();
        return summaryItems(
            C.monthTotals(data ? data.days : {}, self.year(), self.month()),
            false
        );
    });

    // ~~ year view

    self.months = ko.pureComputed(function () {
        var data = self.yearData();
        var days = data ? data.days : {};
        var year = self.year();
        return C.yearMonths(year, firstDay(), self.today()).map(function (month) {
            var total = C.monthTotals(days, year, month.month);
            var bad = total.failed + total.canceled;
            return {
                month: month.month,
                name: moment([year, month.month, 1]).format("MMMM"),
                summary: printsText(total.count) + (bad > 0 ? " · " + bad + " ✗" : ""),
                cells: month.cells.map(function (cell) {
                    if (cell.blank) {
                        return {blank: true};
                    }
                    var day = days[cell.key] || {count: 0, failed: 0, canceled: 0};
                    var dayBad = day.failed + day.canceled;
                    var tip = cell.isFuture
                        ? dayTitle(cell.key)
                        : dayTitle(cell.key) + ": " + printsText(day.count);
                    if (dayBad > 0) {
                        tip +=
                            ", " +
                            _.sprintf(gettext("%(count)d failed or canceled"), {
                                count: dayBad
                            });
                    }
                    return {
                        blank: false,
                        month: month.month,
                        css:
                            "pjhe-calendar-cell " +
                            (cell.isFuture
                                ? "pjhe-calendar-future"
                                : "pjhe-calendar-l" + C.heatLevel(day.count)) +
                            (cell.isToday ? " pjhe-calendar-today" : ""),
                        bad: dayBad > 0,
                        tip: tip
                    };
                })
            };
        });
    });

    self.yearSummary = ko.pureComputed(function () {
        var data = self.yearData();
        var days = data ? data.days : {};
        var total = {count: 0, success: 0, failed: 0, canceled: 0, activeDays: 0};
        Object.keys(days).forEach(function (key) {
            var day = days[key];
            total.count += day.count;
            total.success += day.success;
            total.failed += day.failed;
            total.canceled += day.canceled;
            if (day.count > 0) {
                total.activeDays += 1;
            }
        });
        return summaryItems(total, true);
    });

    // ~~ instance filter (shared with the job table)

    self.instanceOptions = ko.pureComputed(function () {
        return [{value: "all", label: gettext("All")}].concat(
            options.knownInstanceNames().map(function (name) {
                return {value: name, label: name};
            })
        );
    });

    self.selectedInstance = ko.pureComputed({
        read: function () {
            return options.instanceName();
        },
        write: function (value) {
            if (value != null && value !== options.instanceName()) {
                options.changeInstance(value);
            }
        }
    });

    self.showInstanceFilter = ko.pureComputed(function () {
        return options.knownInstanceNames().length > 1;
    });

    // ~~ loading

    /** Loads what the current view shows; nothing while the sub-tab is not on screen. */
    self.load = function () {
        if (!self.isShown) {
            return;
        }
        self.today(new Date());
        var request = ++requestCounter;
        var isMonth = self.view() === "month";
        var params;
        if (isMonth) {
            params = C.weeksRange(
                C.monthWeeks(self.year(), self.month(), firstDay(), null)
            );
            params.mode = "jobs";
        } else {
            params = {
                mode: "days",
                startDay: self.year() + "-01-01",
                endDay: self.year() + "-12-31"
            };
        }
        params.instanceName = options.instanceName() || "all";
        self.isLoading(true);
        options.apiClient.callLoadPrintCalendar(
            params,
            function (data) {
                // only the answer to the last request counts, the user may have clicked on
                if (request !== requestCounter) {
                    return;
                }
                self.isLoading(false);
                if (isMonth) {
                    self.monthData(data);
                } else {
                    self.yearData(data);
                }
            },
            function () {
                if (request === requestCounter) {
                    self.isLoading(false);
                }
            }
        );
    };

    /** The sub-tab came into view. */
    self.shown = function () {
        self.isShown = true;
        self.load();
    };

    /** The sub-tab left the view. */
    self.hidden = function () {
        self.isShown = false;
    };

    // ~~ navigation

    /**
     * Move the calendar by a number of months or years, depending on the view.
     *
     * @param {number} step - Steps to move; negative goes back.
     */
    self.move = function (step) {
        if (self.view() === "year") {
            self.year(self.year() + step);
            self.yearData(null);
        } else {
            var date = new Date(self.year(), self.month() + step, 1);
            self.year(date.getFullYear());
            self.month(date.getMonth());
            self.monthData(null);
        }
        self.load();
    };

    /** Show the previous month or year. */
    self.previous = function () {
        self.move(-1);
    };

    /** Show the next month or year. */
    self.next = function () {
        self.move(1);
    };

    /** Show the current month or year. */
    self.goToday = function () {
        var today = new Date();
        self.year(today.getFullYear());
        self.month(today.getMonth());
        self.monthData(null);
        self.yearData(null);
        self.load();
    };

    /** Switch the calendar to the month view. */
    self.showMonthView = function () {
        if (self.view() !== "month") {
            self.view("month");
            self.monthData(null);
            self.load();
        }
    };

    /** Switch the calendar to the year view. */
    self.showYearView = function () {
        if (self.view() !== "year") {
            self.view("year");
            self.yearData(null);
            self.load();
        }
    };

    /** From the year view to one of its months. */
    self.openMonth = function (month) {
        self.month(month);
        self.view("month");
        self.monthData(null);
        self.load();
    };

    // ~~ jobs and the day dialog

    /**
     * Return the day dialog element.
     *
     * @returns {jQuery} Dialog.
     */
    function dayDialog() {
        return $(options.dayDialogSelector);
    }

    /** Runs then() once the dialog is fully closed: Bootstrap 2 cannot stack modals. */
    function afterHidden(dialog, then) {
        if (!dialog.is(":visible")) {
            then();
            return;
        }
        dialog.on("hidden.pjheCalendar", function (event) {
            // tooltips and the like inside the dialog send "hidden" too
            if (event.target !== dialog[0]) {
                return;
            }
            dialog.off("hidden.pjheCalendar");
            then();
        });
        dialog.modal("hide");
    }

    self.day = {
        key: ko.observable(null),
        title: ko.observable(""),
        rows: ko.observableArray([]),
        summary: ko.observableArray([])
    };

    /** Opens a job from a chip; a change in its dialog reloads the calendar by itself. */
    self.openJob = function (chipItem) {
        options.openJob(chipItem.databaseId, function () {});
    };

    /** Opens the dialog with every print of one day ("YYYY-MM-DD"); not for a day without. */
    self.showDay = function (key) {
        options.apiClient.callLoadPrintCalendar(
            {
                mode: "jobs",
                startDay: key,
                endDay: key,
                instanceName: options.instanceName() || "all"
            },
            function (data) {
                var jobs = data.jobs || [];
                if (jobs.length === 0) {
                    return;
                }
                var total = data.totals;
                self.day.key(key);
                self.day.title(
                    _.sprintf(gettext("Prints on %(day)s"), {day: dayTitle(key)})
                );
                self.day.rows(
                    jobs.map(function (job) {
                        return {
                            databaseId: job.databaseId,
                            css: "pjhe-calendar-status pjhe-calendar-" + job.status,
                            icon: "fa " + STATUS_ICONS[job.status],
                            statusText: statusText(job.status),
                            time: (job.start || "?") + " – " + (job.end || "?"),
                            fileName: job.fileName,
                            duration: C.durationText(job.duration),
                            instanceName: job.instanceName || "-",
                            weight:
                                job.weight == null
                                    ? "-"
                                    : C.weightText(job.weight, LOCALE)
                        };
                    })
                );
                var summary = [
                    {value: total.count, label: ngettext("print", "prints", total.count)},
                    {value: total.success, label: gettext("successful")}
                ];
                if (total.failed > 0) {
                    summary.push({value: total.failed, label: gettext("failed")});
                }
                if (total.canceled > 0) {
                    summary.push({value: total.canceled, label: gettext("canceled")});
                }
                summary.push({value: C.durationText(total.duration), label: ""});
                summary.push({
                    value: C.weightText(total.weight, LOCALE),
                    label: gettext("filament")
                });
                self.day.summary(summary);
                dayDialog().modal("show");
            }
        );
    };

    /** A print in the day dialog: its own dialog, then back to the day. */
    self.openJobFromDay = function (row) {
        var key = self.day.key();
        afterHidden(dayDialog(), function () {
            options.openJob(row.databaseId, function () {
                self.showDay(key);
            });
        });
    };

    /** The day of the dialog in the job table. */
    self.showDayInJobList = function () {
        var key = self.day.key();
        afterHidden(dayDialog(), function () {
            options.showDayInJobList(key);
        });
    };

    /** Close the day dialog. */
    self.closeDay = function () {
        dayDialog().modal("hide");
    };
}
