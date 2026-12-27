"""The CSV file: what the export writes is what the import reads, or it says why not."""

import csv
import datetime
import io
import logging
import math

import pytest

from octoprint_PrintJobHistoryExtended.common import CSVExportImporter
from octoprint_PrintJobHistoryExtended.common.CSVExportImporter import (
    ALL_COLUMNS,
    ALL_COLUMNS_SORTED,
    COLUMN_DURATION,
    COLUMN_END_DATETIME,
    COLUMN_FILE_NAME,
    COLUMN_INSTANCE,
    COLUMN_NOTE,
    COLUMN_OTHER_COSTS,
    COLUMN_PRINT_RESULT,
    COLUMN_START_DATETIME,
)
from octoprint_PrintJobHistoryExtended.models.CostModel import CostModel
from octoprint_PrintJobHistoryExtended.models.FilamentModel import FilamentModel
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel

ROW = {
    COLUMN_PRINT_RESULT: "success",
    COLUMN_START_DATETIME: "2026-12-19 10:07:12",
    COLUMN_DURATION: "1h2m3s",
    COLUMN_FILE_NAME: "a.gcode",
}


def to_csv(*rows, columns=None):
    """CSV text of rows given as dicts, with the columns of the first one."""
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\n")
    columns = columns or list(rows[0])
    writer.writerow(columns)
    writer.writerows([row[column] for column in columns] for row in rows)
    return out.getvalue()


@pytest.fixture
def read(tmp_path):
    """Import a CSV text or bytes; returns the jobs and the errors."""

    def parse(content):
        path = tmp_path / "import.csv"
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        errors = []
        jobs = CSVExportImporter.parseCSV(
            str(path), lambda line: None, errors, logging.getLogger("test")
        )
        assert not path.exists()
        return jobs, errors

    return parse


@pytest.fixture
def read_value(read):
    """Import one row with a value in one column; returns the job and the errors."""

    def parse(column, value):
        jobs, errors = read(to_csv(dict(ROW, **{column: value})))
        return (jobs[0] if jobs else None), errors

    return parse


def make_job(**values):
    job = PrintJobModel()
    job.fileName = "a.gcode"
    job.printStatusResult = "success"
    job.printStartDateTime = datetime.datetime(2026, 12, 19, 10, 7, 12)
    job.duration = 60
    for name, value in values.items():
        setattr(job, name, value)
    return job


def export(*jobs):
    return "".join(CSVExportImporter.transform2CSV(jobs))


# --- texts, encoding and lines ----------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        'a "quoted" word',
        '"',
        "one, two; three",
        "Grüße, 日本 \U0001f44d",
        "first\nsecond\n\nfourth",
        "first\r\nsecond",
        " blanks around ",
        "back\\slash",
        "=1+1",
    ],
)
def test_texts_survive_a_round_trip(read, text):
    jobs, errors = read(export(make_job(noteText=text, fileName=text)))

    assert errors == []
    assert [(job.noteText, job.fileName) for job in jobs] == [(text, text)]


def test_the_line_break_the_note_editor_adds_is_left_out(read):
    jobs, _ = read(export(make_job(noteText="fine\n"), make_job(noteText="\n")))

    assert [job.noteText for job in jobs] == ["fine", None]


def test_every_cell_is_quoted_and_lines_end_with_a_line_feed():
    text = export(make_job())

    assert text.startswith('"Instance","User",')
    assert text.endswith('"\n')
    assert "\r" not in text
    assert text.count("\n") == 2


def test_a_file_saved_by_a_spreadsheet_is_read(read):
    content = to_csv(ROW).replace("\n", "\r\n").encode("utf-8-sig")

    jobs, errors = read(content)

    assert errors == []
    assert [job.fileName for job in jobs] == ["a.gcode"]


def test_another_encoding_is_one_clear_error(read):
    rows = [dict(ROW, **{COLUMN_DURATION: "x"})] * 2000
    rows.append(dict(ROW, **{COLUMN_FILE_NAME: "Würfel.gcode"}))

    jobs, errors = read(to_csv(*rows).encode("cp1252"))

    assert jobs == []
    assert errors == [
        "The file is not UTF-8 encoded. Save it as CSV UTF-8 and try again."
    ]


def test_empty_lines_are_skipped(read):
    header, row = to_csv(ROW).splitlines()

    jobs, errors = read("\n".join([header, "", row, ",,,", '"","","",""', " ", row, ""]))

    assert errors == []
    assert len(jobs) == 2


def test_missing_cells_are_empty_and_surplus_ones_an_error(read):
    columns = [*ROW, COLUMN_NOTE]
    row = ",".join(ROW.values())

    jobs, errors = read("\n".join([",".join(columns), row, row + ",n,,", ""]))
    assert (len(jobs), errors) == (2, [])
    assert [job.noteText for job in jobs] == [None, "n"]

    jobs, errors = read("\n".join([",".join(columns), row + ",n,,x"]))
    assert jobs == []
    assert errors == ["[2] more cells than the header has columns"]


def test_quotes_that_are_not_doubled_are_an_error_and_not_a_changed_text(read):
    # What the export wrote before.
    header, row = to_csv(ROW).splitlines()
    broken = row.replace("a.gcode", 'a "best" one')

    jobs, errors = read("\n".join([header, broken, row, broken]))

    assert jobs == []
    assert [error[:18] for error in errors] == [
        "[2] no valid CSV (",
        "[4] no valid CSV (",
    ]


def test_a_quote_that_is_never_closed_does_not_swallow_rows(read):
    header, row = to_csv(ROW).splitlines()

    jobs, errors = read("\n".join([header, row, row[:-1], row]))

    assert jobs == []
    assert len(errors) == 1 and errors[0].startswith("[3] no valid CSV")


# --- header -----------------------------------------------------------------------------


def test_the_columns_of_the_last_file_are_forgotten(read):
    read(to_csv({COLUMN_NOTE: "n", **ROW}))

    # Same number of columns, but the first one is unknown.
    jobs, errors = read(to_csv({"Something": "else", **ROW}))

    assert errors == []
    assert jobs[0].noteText is None
    jobs, _ = read(to_csv(dict(ROW, **{COLUMN_NOTE: "second"})))
    assert jobs[0].noteText == "second"
    assert jobs[0].fileName == "a.gcode"


def test_the_missing_mandatory_columns_are_named(read):
    jobs, errors = read('\n"File Name","Note"\n"a.gcode","n"\n')

    assert jobs == []
    assert errors == [
        "[2] The mandatory column '" + label + "' is missing."
        for label in (COLUMN_PRINT_RESULT, COLUMN_START_DATETIME, COLUMN_DURATION)
    ]


def test_another_delimiter_is_pointed_out(read):
    _, errors = read(to_csv(ROW).replace('","', '";"'))

    assert "[1] The columns have to be separated by commas." in errors


@pytest.mark.parametrize(
    "label", [COLUMN_START_DATETIME, "Start Datetime [dd.mm.yyyy hh:mm]"]
)
def test_a_column_twice_is_an_error(read, label):
    header, row = to_csv(ROW).splitlines()

    jobs, errors = read(f'{header},"{label}"\n{row},"2026-01-01"\n')

    assert jobs == []
    assert errors == [
        "[1] The column '" + COLUMN_START_DATETIME + "' appears more than once."
    ]


def test_unknown_columns_are_ignored_even_twice(read):
    header, row = to_csv(ROW).splitlines()

    jobs, errors = read(f'{header},"","","x","x"\n{row},"1","2","3","4"\n')

    assert (len(jobs), errors) == (1, [])


# --- errors -----------------------------------------------------------------------------


def test_every_wrong_row_is_named_by_the_line_an_editor_shows(read):
    good = dict(ROW, **{COLUMN_NOTE: "two\nlines"})
    text = to_csv(
        good,
        dict(good, **{COLUMN_DURATION: "soon"}),
        good,
        dict(good, **{COLUMN_START_DATETIME: "", COLUMN_PRINT_RESULT: "great"}),
    )

    jobs, errors = read(text)

    assert jobs == []
    assert [error.split(" ")[0] for error in errors] == ["[4]", "[8]", "[8]"]
    assert "Duration: 'soon'" in errors[0]


def test_the_list_of_errors_is_cut(read):
    jobs, errors = read(to_csv(*[dict(ROW, **{COLUMN_DURATION: "x"})] * 53))

    assert jobs == []
    assert len(errors) == 51
    assert errors[49].startswith("[51] ")
    assert errors[50] == "... and 3 more"


@pytest.mark.parametrize("nothing", ["", "-", " - "])
@pytest.mark.parametrize(
    "column", [COLUMN_PRINT_RESULT, COLUMN_START_DATETIME, COLUMN_FILE_NAME]
)
def test_a_job_needs_result_start_and_file(read_value, column, nothing):
    assert read_value(column, nothing) == (None, [f"[2] {column}: a value is needed"])


def test_a_failure_says_nothing_about_the_server(tmp_path):
    errors = []

    jobs = CSVExportImporter.parseCSV(
        str(tmp_path / "gone.csv"), lambda line: None, errors, logging.getLogger("test")
    )

    assert jobs == []
    assert len(errors) == 1
    assert "gone.csv" not in errors[0]


# --- values -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, seconds",
    [("3600", 3600), ("22.34", 22), ("2h3m", 7380), (" 1d 1h ", 90000), ("0s", 0)],
)
def test_durations(read_value, text, seconds):
    job, errors = read_value(COLUMN_DURATION, text)

    assert errors == []
    assert job.duration == seconds


@pytest.mark.parametrize("nothing", ["", "-"])
def test_a_job_may_come_without_a_duration(read_value, nothing):
    # The export writes "-" for it.
    job, errors = read_value(COLUMN_DURATION, nothing)

    assert errors == []
    assert job.duration is None


@pytest.mark.parametrize("text", ["2 hours", "02:03:00", "h", "-1", "1,5"])
def test_other_durations_are_errors(read_value, text):
    job, (error,) = read_value(COLUMN_DURATION, text)

    assert job is None
    assert error.startswith(f"[2] Duration: '{text}' is not a duration")


@pytest.mark.parametrize("text, number", [("1000", 1000), ("1000.0", 1000), ("0", 0)])
def test_whole_numbers(read_value, text, number):
    job, errors = read_value("File Size [bytes]", text)

    assert errors == []
    assert job.fileSize == number and isinstance(job.fileSize, int)


@pytest.mark.parametrize("text", ["1000.5", "nan", "x", "1,000"])
def test_no_whole_numbers(read_value, text):
    job, (error,) = read_value("File Size [bytes]", text)

    assert job is None
    assert error.startswith(f"[2] File Size [bytes]: '{text}' is not a")


NUMBER_COLUMNS = [
    ("Diameter [mm]", "diameter"),
    ("Density [g/cm3]", "density"),
    ("Used Length [mm]", "usedLength"),
    ("Calculated Length [mm]", "calculatedLength"),
    ("Used Weight [g]", "usedWeight"),
    ("Used Filament Cost", "usedCost"),
]
COST_COLUMNS = [
    ("Estimated Filament Cost", "filamentCost"),
    ("Estimated Electricity Cost", "electricityCost"),
    ("Estimated Printer Cost", "printerCost"),
    ("Spare Parts Cost", "sparePartsCost"),
]


@pytest.mark.parametrize("column, name", NUMBER_COLUMNS)
@pytest.mark.parametrize("text", ["1000", "1000.0", "1000.5", " 0.25 "])
def test_numbers_of_the_filament(read_value, column, name, text):
    job, errors = read_value(column, text)

    assert errors == []
    assert getattr(job.getFilamentModelByToolId("total"), name) == float(text)


@pytest.mark.parametrize("column, name", COST_COLUMNS)
def test_costs_are_added_up(read_value, column, name):
    job, errors = read_value(column, "1.5")

    assert errors == []
    assert getattr(job.getCosts(), name) == 1.5
    assert job.getCosts().totalCosts == 1.5


@pytest.mark.parametrize("column", [c for c, _ in NUMBER_COLUMNS + COST_COLUMNS])
@pytest.mark.parametrize("text", ["nan", "inf", "-Infinity", "1e999", "1_000", "x"])
def test_no_numbers(read_value, column, text):
    assert read_value(column, text) == (
        None,
        [f"[2] {column}: '{text}' is not a number"],
    )


@pytest.mark.parametrize("column", ["Used Weight [g]", "Spare Parts Cost"])
def test_a_decimal_comma_is_explained(read_value, column):
    assert read_value(column, "1,5")[1] == [
        f"[2] {column}: '1,5' is not a number (use a point as decimal separator)"
    ]


def test_a_job_without_costs_gets_no_costs(read_value):
    job, errors = read_value("Used Filament Cost", "1.5")

    assert errors == []
    assert job.getCosts() is None


@pytest.mark.parametrize(
    "text, label, cost",
    [("Delivery:2.5", "Delivery", 2.5), (":3", None, 3.0), ("a:b: 1", "a:b", 1.0)],
)
def test_other_costs(read_value, text, label, cost):
    job, errors = read_value(COLUMN_OTHER_COSTS, text)

    assert errors == []
    costs = job.getCosts()
    assert (costs.otherCostLabel, costs.otherCost, costs.totalCosts) == (
        label,
        cost,
        cost,
    )


@pytest.mark.parametrize("text", ["2.5", "Delivery", "Delivery:", "Delivery:2,5"])
def test_other_costs_without_label_or_number(read_value, text):
    job, (error,) = read_value(COLUMN_OTHER_COSTS, text)

    assert job is None
    assert error.startswith("[2] " + COLUMN_OTHER_COSTS + ": ")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("2026-12-19 10:07:12", datetime.datetime(2026, 12, 19, 10, 7, 12)),
        ("2026-12-19T10:07", datetime.datetime(2026, 12, 19, 10, 7)),
        ("19.12.2026 10:07", datetime.datetime(2026, 12, 19, 10, 7)),
        ("19.12.2026", datetime.datetime(2026, 12, 19)),
    ],
)
def test_dates(read_value, text, expected):
    job, errors = read_value(COLUMN_END_DATETIME, text)

    assert errors == []
    assert job.printEndDateTime == expected


def test_a_date_with_a_time_zone_becomes_local_time(read_value):
    job, errors = read_value(COLUMN_START_DATETIME, "2026-12-19 10:07:12+00:00")

    utc = datetime.datetime(2026, 12, 19, 10, 7, 12, tzinfo=datetime.timezone.utc)
    assert errors == []
    assert job.printStartDateTime == utc.astimezone().replace(tzinfo=None)


@pytest.mark.parametrize("text", ["12/19/2026", "2026-13-01", "today"])
def test_other_dates_are_errors(read_value, text):
    job, (error,) = read_value(COLUMN_START_DATETIME, text)

    assert job is None
    assert error == (
        f"[2] {COLUMN_START_DATETIME}: '{text}' is not a date like 2026-01-31 14:30:00"
    )


@pytest.mark.parametrize(
    "text, result",
    [("failed", "failed"), ("Success ", "success"), ("0", "canceled"), ("2", "failed")],
)
def test_results(read_value, text, result):
    job, errors = read_value(COLUMN_PRINT_RESULT, text)

    assert errors == []
    assert job.printStatusResult == result


def test_other_results_are_errors(read_value):
    assert read_value(COLUMN_PRINT_RESULT, "done")[1] == [
        f"[2] {COLUMN_PRINT_RESULT}: 'done' is not success, canceled or failed"
    ]


# --- the format as a whole --------------------------------------------------------------


@pytest.mark.parametrize(
    "start, end, text",
    [
        (
            "Start Datetime [yyyy-mm-dd hh:mm]",
            "End Datetime [yyyy-mm-dd hh:mm]",
            "2026-12-19 10:07",
        ),
        (
            "Start Datetime [dd.mm.yyyy hh:mm]",
            "End Datetime [dd.mm.yyyy hh:mm]",
            "19.12.2026 10:07",
        ),
    ],
)
def test_files_of_older_versions_are_read(read, start, end, text):
    row = dict(ROW, **{end: text})
    row[start] = text
    del row[COLUMN_START_DATETIME]

    jobs, errors = read(to_csv(row))

    assert errors == []
    expected = datetime.datetime(2026, 12, 19, 10, 7)
    assert (jobs[0].printStartDateTime, jobs[0].printEndDateTime) == (expected, expected)


def test_seconds_are_exported(read):
    text = export(make_job())

    (row,) = csv.DictReader(io.StringIO(text))
    assert row["Start Datetime [yyyy-mm-dd hh:mm:ss]"] == "2026-12-19 10:07:12"
    assert row["End Datetime [yyyy-mm-dd hh:mm:ss]"] == "-"


def test_a_job_with_empty_temperatures_can_be_read_again(read):
    # The edit dialog stores an emptied field as empty text.
    text = to_csv(dict(ROW, **{"Temperatures [bed:temp toolX:temp]": "bed:- tool0:- "}))
    jobs, _ = read(text)
    for temperature in jobs[0].getTemperatureModels():
        temperature.sensorValue = ""

    jobs, errors = read(export(jobs[0]))

    assert errors == []
    assert [t.sensorValue for t in jobs[0].getTemperatureModels()] == ["-", "-"]


def values_of(job):
    """All values a CSV file holds, as they are stored."""
    filament = job.getFilamentModelByToolId("total")
    costs = job.getCosts()
    values = {
        name: getattr(job, name)
        for name in (
            "instanceName userName printStatusResult printStartDateTime "
            "printEndDateTime duration fileName filePathName fileSize printedLayers "
            "printedHeight noteText"
        ).split()
    }
    values["temperatures"] = [
        (t.sensorName, float(t.sensorValue)) for t in job.getTemperatureModels()
    ]
    for model, names in (
        (filament, ["vendor", "spoolName", "material"] + [n for _, n in NUMBER_COLUMNS]),
        (
            costs,
            ["totalCosts", "otherCostLabel", "otherCost"] + [n for _, n in COST_COLUMNS],
        ),
    ):
        values.update((name, getattr(model, name)) for name in names)
    return values


def test_the_example_fills_every_column(plugin):
    text = export(plugin._createSamplePrintModel())

    (row,) = csv.DictReader(io.StringIO(text))
    assert list(row) == ALL_COLUMNS_SORTED
    assert [label for label, value in row.items() if value in ("", "-", "#")] == []
    assert row[COLUMN_INSTANCE] == "Workshop"


def test_the_example_reads_back_with_the_same_values(plugin, read):
    sample = plugin._createSamplePrintModel()

    jobs, errors = read(export(sample))

    assert errors == []
    values = values_of(jobs[0])
    assert values == values_of(sample)
    assert None not in values.values()


def test_the_example_is_a_plausible_print(plugin):
    sample = plugin._createSamplePrintModel()
    filament = sample.getFilamentModelByToolId("total")
    costs = sample.getCosts()

    printTime = (sample.printEndDateTime - sample.printStartDateTime).total_seconds()
    assert sample.duration == printTime > 0
    assert sample.printStatusResult == "success"
    current, total = sample.printedLayers.split(" / ")
    assert current == total
    area = math.pi * (filament.diameter / 2) ** 2
    grams = area * filament.usedLength / 1000 * filament.density
    assert filament.usedWeight == pytest.approx(grams, abs=0.05)
    assert costs.filamentCost == filament.usedCost
    parts = [getattr(costs, name) for _, name in COST_COLUMNS] + [costs.otherCost]
    assert costs.totalCosts == pytest.approx(sum(parts))


def test_a_filament_or_cost_without_values_is_exported_as_nothing():
    job = make_job()
    total = FilamentModel()
    total.toolId = "total"
    job.addFilamentModel(total)
    job.setCosts(CostModel())

    (row,) = csv.DictReader(io.StringIO(export(job)))

    assert {value for label, value in row.items() if label not in ROW} == {"-"}


def test_the_column_list_is_the_one_of_the_code(plugin):
    columns = CSVExportImporter.columnList()

    assert [column["label"] for column in columns] == ALL_COLUMNS_SORTED
    assert set(ALL_COLUMNS) == set(ALL_COLUMNS_SORTED)
    assert {column["label"] for column in columns if column["mandatory"]} == set(ROW)
    assert all(isinstance(column["description"], str) for column in columns)
    assert plugin.get_template_vars()["csvColumns"] == columns
