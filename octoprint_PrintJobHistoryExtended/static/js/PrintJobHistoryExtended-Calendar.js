/**
 * Date and layout helpers of the print calendar.
 * Pure functions, so they also run under Node for the tests; exported as
 * `PrintJobHistoryExtendedCalendar` in the browser and as a CommonJS module.
 *
 * Author: Ajimaru
 * License: AGPLv3
 */
(function (root) {
    "use strict";

    var MAX_CHIPS = 3;

    /**
     * Pad a number below ten with a leading zero.
     *
     * @param {number} value - Number to pad.
     * @returns {string} Two-digit number.
     */
    function pad(value) {
        return (value < 10 ? "0" : "") + value;
    }

    /** "YYYY-MM-DD" of a local date, the key the server uses for a day. */
    function dayKey(date) {
        return (
            date.getFullYear() +
            "-" +
            pad(date.getMonth() + 1) +
            "-" +
            pad(date.getDate())
        );
    }

    /** The local date of a day key. */
    function keyDate(key) {
        var parts = String(key).split("-");
        return new Date(
            parseInt(parts[0], 10),
            parseInt(parts[1], 10) - 1,
            parseInt(parts[2], 10)
        );
    }

    /** A day key as the job table's date filter writes it ("dd.mm.yyyy"). */
    function tableDate(key) {
        var parts = String(key).split("-");
        return parts[2] + "." + parts[1] + "." + parts[0];
    }

    /** 0 = Sunday ... 6 = Saturday, from the language; Monday when unknown. */
    function firstDayOfWeek(localeFirstDay) {
        return typeof localeFirstDay === "number" &&
            localeFirstDay >= 0 &&
            localeFirstDay <= 6
            ? localeFirstDay
            : 1;
    }

    /** Weekday names given Sunday first (as moment has them), starting at firstDay. */
    function rotateWeekdays(names, firstDay) {
        return names.slice(firstDay).concat(names.slice(0, firstDay));
    }

    /**
     * The whole weeks a month (0-11) touches; each day with its key and day number,
     * and whether it lies in the month and is today.
     */
    function monthWeeks(year, month, firstDay, today) {
        var offset = (new Date(year, month, 1).getDay() - firstDay + 7) % 7;
        var length = new Date(year, month + 1, 0).getDate();
        var todayKey = today ? dayKey(today) : null;
        var weeks = [];
        for (var w = 0; w < Math.ceil((offset + length) / 7); w++) {
            var week = [];
            for (var d = 0; d < 7; d++) {
                // Built from the calendar date, so a daylight saving change never shifts a day.
                var date = new Date(year, month, 1 - offset + w * 7 + d);
                var key = dayKey(date);
                week.push({
                    key: key,
                    day: date.getDate(),
                    inMonth: date.getMonth() === month,
                    isToday: key === todayKey
                });
            }
            weeks.push(week);
        }
        return weeks;
    }

    /** First and last day key shown by the weeks. */
    function weeksRange(weeks) {
        return {
            startDay: weeks[0][0].key,
            endDay: weeks[weeks.length - 1][6].key
        };
    }

    /**
     * The twelve months of a year for the overview: leading blanks up to the first
     * weekday, then the days with their key and whether they are today or still to come.
     */
    function yearMonths(year, firstDay, today) {
        var todayKey = today ? dayKey(today) : null;
        var months = [];
        for (var month = 0; month < 12; month++) {
            var cells = [];
            var offset = (new Date(year, month, 1).getDay() - firstDay + 7) % 7;
            for (var b = 0; b < offset; b++) {
                cells.push({blank: true});
            }
            var length = new Date(year, month + 1, 0).getDate();
            for (var d = 1; d <= length; d++) {
                var date = new Date(year, month, d);
                var key = dayKey(date);
                cells.push({
                    blank: false,
                    key: key,
                    day: d,
                    isToday: key === todayKey,
                    isFuture: today ? date > today && key !== todayKey : false
                });
            }
            months.push({month: month, cells: cells});
        }
        return months;
    }

    /** Shade of a day in the year view: 0 none, 1 one, 2 two or three, 3 four or five, 4 more. */
    function heatLevel(count) {
        if (!count) {
            return 0;
        }
        if (count === 1) {
            return 1;
        }
        if (count <= 3) {
            return 2;
        }
        return count <= 5 ? 3 : 4;
    }

    /** The file name without folders and without the g-code extensions. */
    function fileLabel(fileName) {
        var name = String(fileName == null ? "" : fileName);
        name = name.substring(name.lastIndexOf("/") + 1);
        var short = name.replace(/\.(gcode|gco|g)(\.3mf)?$/i, "").replace(/\.3mf$/i, "");
        return short.length > 0 ? short : name;
    }

    /** Jobs by day key, in the order given (the server sorts them by start). */
    function jobsByDay(jobs) {
        var days = {};
        (jobs || []).forEach(function (job) {
            (days[job.day] = days[job.day] || []).push(job);
        });
        return days;
    }

    /** The first chips of a day and how many more prints the day has. */
    function dayChips(jobs, max) {
        var limit = typeof max === "number" ? max : MAX_CHIPS;
        var list = jobs || [];
        return {chips: list.slice(0, limit), more: Math.max(list.length - limit, 0)};
    }

    /**
     * The day summaries of one month (0-11) added up; the month view also loads the
     * days of the neighbouring months that fill its first and last week.
     */
    function monthTotals(days, year, month) {
        var prefix = year + "-" + pad(month + 1) + "-";
        var total = {
            count: 0,
            success: 0,
            failed: 0,
            canceled: 0,
            duration: 0,
            weight: 0
        };
        var activeDays = 0;
        Object.keys(days || {}).forEach(function (key) {
            if (key.indexOf(prefix) !== 0) {
                return;
            }
            var day = days[key];
            Object.keys(total).forEach(function (field) {
                total[field] += day[field] || 0;
            });
            if (day.count > 0) {
                activeDays += 1;
            }
        });
        total.activeDays = activeDays;
        return total;
    }

    /** Successful share in whole percent, null without prints. */
    function successRate(summary) {
        if (!summary || !summary.count) {
            return null;
        }
        return Math.round((summary.success * 100) / summary.count);
    }

    /** "1 h 04 min", "26 min"; seconds below a minute count as 0 min. */
    function durationText(seconds) {
        var minutes = Math.round((seconds || 0) / 60);
        var hours = Math.floor(minutes / 60);
        if (hours === 0) {
            return minutes + " min";
        }
        return hours + " h " + pad(minutes % 60) + " min";
    }

    var numberFormats = {};

    /**
     * Format a number with a fixed number of decimals, using a cached format.
     *
     * @param {number} value - Number.
     * @param {number} digits - Number of decimals.
     * @param {string} [locale] - Locale tag; underscores are allowed.
     * @returns {string} Formatted number.
     */
    function numberText(value, digits, locale) {
        var tag = locale ? String(locale).replace(/_/g, "-") : undefined;
        var key = tag + "|" + digits;
        if (!numberFormats[key]) {
            var options = {minimumFractionDigits: digits, maximumFractionDigits: digits};
            try {
                numberFormats[key] = new Intl.NumberFormat(tag, options);
            } catch (e) {
                numberFormats[key] = new Intl.NumberFormat(undefined, options);
            }
        }
        return numberFormats[key].format(value);
    }

    /** Filament in grams up to a kilogram, then in kilograms. */
    function weightText(grams, locale) {
        var value = grams || 0;
        if (value >= 1000) {
            return numberText(value / 1000, 2, locale) + " kg";
        }
        return numberText(value, 0, locale) + " g";
    }

    var api = {
        MAX_CHIPS: MAX_CHIPS,
        dayKey: dayKey,
        keyDate: keyDate,
        tableDate: tableDate,
        firstDayOfWeek: firstDayOfWeek,
        rotateWeekdays: rotateWeekdays,
        monthWeeks: monthWeeks,
        weeksRange: weeksRange,
        yearMonths: yearMonths,
        heatLevel: heatLevel,
        fileLabel: fileLabel,
        jobsByDay: jobsByDay,
        dayChips: dayChips,
        monthTotals: monthTotals,
        successRate: successRate,
        durationText: durationText,
        weightText: weightText
    };

    if (typeof module !== "undefined" && module.exports) {
        module.exports = api;
    }
    if (root) {
        root.PrintJobHistoryExtendedCalendar = api;
    }
})(typeof window !== "undefined" ? window : null);
