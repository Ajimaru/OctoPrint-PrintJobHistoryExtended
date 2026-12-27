"""Formatting and conversion helpers of StringUtils."""

from datetime import datetime, timedelta

import pytest

from octoprint_PrintJobHistoryExtended.common import StringUtils


def test_multiple_replace():
    assert StringUtils.multiple_replace("a-b_c", {"-": " ", "_": "."}) == "a b.c"


@pytest.mark.parametrize(
    "seconds, text",
    [(0, "0s"), (59, "59s"), (61, "1m1s"), (3723, "1h2m3s"), (90061, "1d1h1m1s")],
)
def test_seconds_to_text(seconds, text):
    assert StringUtils.secondsToText(seconds) == text


@pytest.mark.parametrize("nothing", [None, "", "-"])
def test_an_unknown_duration_has_no_text(nothing):
    assert StringUtils.secondsToText(nothing) == ""


@pytest.mark.parametrize(
    "text, seconds",
    [
        ("1d1h1m1s", 90061),
        ("1h2m3s", 3723),
        ("1m1s", 61),
        ("42s", 42),
        ("0s", 0),
        ("2h3m", 7380),
        ("1d1h", 90000),
        ("1d30s", 86430),
        ("45m", 2700),
        (" 1h 2m  3s ", 3723),
        ("2 h 3 m", 7380),
        ("3600", 3600),
        ("22.34", 22),
        ("22.340769225993427", 22),
    ],
)
def test_duration_to_seconds(text, seconds):
    assert StringUtils.durationToSeconds(text) == seconds


@pytest.mark.parametrize(
    "text",
    ["later", "", "h", "1m3sfoo", "3m2h", "1h1h", "2:03", "22,34", "-5", "1.5h", "nan"],
)
def test_anything_else_is_no_duration(text):
    assert StringUtils.durationToSeconds(text) is None


def test_duration_round_trip():
    for seconds in (5, 125, 7384, 200000):
        assert (
            StringUtils.durationToSeconds(StringUtils.secondsToText(seconds)) == seconds
        )


def test_format_time_delta():
    delta = timedelta(days=5, hours=8, minutes=4, seconds=2)

    assert StringUtils.formatTimeDelta(delta) == "05d 08h 04m 02s"
    assert StringUtils.formatTimeDelta(delta, "{H}h {S}s") == "128h 242s"
    assert StringUtils.formatTimeDelta(delta + timedelta(weeks=4), "{W}w {D}d") == "4w 5d"
    assert StringUtils.formatTimeDelta(3600) == ""


@pytest.mark.parametrize(
    "delta, text",
    [
        (timedelta(weeks=1, days=2, hours=3, minutes=4, seconds=5), "1w 2d 3h 4m 5s"),
        (timedelta(days=2, hours=3), "2d 3h 0m 0s"),
        (timedelta(hours=3, seconds=5), "3h 0m 5s"),
        (timedelta(minutes=4, seconds=5), "4m 5s"),
        (timedelta(seconds=5), "5s"),
        (timedelta(0), ""),
    ],
)
def test_compact_time_delta(delta, text):
    assert StringUtils.compactTimeDeltaFormatter(delta) == text


def test_compact_time_delta_needs_a_timedelta():
    assert StringUtils.compactTimeDeltaFormatter(60) == ""


def test_date_and_datetime_parsing():
    assert StringUtils.transformToDateTimeOrNone("12.03.2013") == datetime(2013, 3, 12)
    assert StringUtils.transformToDateTimeOrNone("12.03.2013 14:45") == datetime(
        2013, 3, 12, 14, 45
    )
    assert StringUtils.transformToDateTimeOrNone("") is None
    assert StringUtils.transformToDateTimeOrNone(None) is None


@pytest.mark.parametrize(
    "value, as_float, as_float_or_zero, as_int",
    [
        ("1.5", 1.5, 1.5, None),
        ("7", 7.0, 7.0, 7),
        ("", None, 0.0, None),
        ("  ", None, 0.0, None),
        ("abc", None, 0.0, None),
        (None, None, 0.0, None),
    ],
)
def test_number_conversions(value, as_float, as_float_or_zero, as_int):
    assert StringUtils.transformToFloatOrNone(value) == as_float
    assert StringUtils.transformToFloatOrZero(value) == as_float_or_zero
    assert StringUtils.transformToIntOrNone(value) == as_int


def test_format_float_save():
    assert (
        StringUtils.formatFloatSave(StringUtils.FLOAT_DEFAULT_FORMAT, 1.234, "-")
        == "1.23"
    )
    assert (
        StringUtils.formatFloatSave(StringUtils.FLOAT_DEFAULT_FORMAT, "1.2", "-") == "-"
    )
    assert StringUtils.formatFloatSave(StringUtils.FLOAT_DEFAULT_FORMAT, None, "-") == "-"


def test_empty_checks():
    assert StringUtils.isEmpty(None) and StringUtils.isEmpty(" ")
    assert StringUtils.isNotEmpty(0) and StringUtils.isNotEmpty("x")


@pytest.mark.parametrize(
    "size, text",
    [
        (None, ""),
        (512, "512.0B"),
        (2048, "2.0KB"),
        (5 * 1024**2, "5.0MB"),
        (3 * 1024**3, "3.0GB"),
        (2 * 1024**4, "2.0TB"),
    ],
)
def test_formatted_size(size, text):
    assert StringUtils.get_formatted_size(size) == text


def test_byte_and_text_conversions():
    assert StringUtils.to_bytes(None) is None
    assert StringUtils.to_bytes("ä") == "ä".encode()
    assert StringUtils.to_bytes(12) == b"12"
    assert StringUtils.to_bytes(b"raw") == b"raw"
    assert StringUtils.to_unicode(None) is None
    assert StringUtils.to_unicode("ä".encode()) == "ä"
    assert StringUtils.to_unicode(3.5) == "3.5"
    assert StringUtils.to_native_str(b"x") == "x"


def test_print_methods_of_a_class(capsys):
    class Sample:
        def first(self):
            pass

    StringUtils.printMethodeFromClass(Sample)

    assert "first" in capsys.readouterr().out
