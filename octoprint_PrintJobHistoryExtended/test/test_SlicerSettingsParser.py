import io
import logging
import os

import pytest

from octoprint_PrintJobHistoryExtended.common import StringUtils
from octoprint_PrintJobHistoryExtended.common.SlicerSettingsParser import (
    SlicerSettingsParser,
)

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def test_parseSettings():

    gcodeForParsing = os.path.join(FIXTURES, "PRUSA_Treefrog_0.2mm_FLEX_MK3S_1h5m.gcode")

    testLogger = logging.getLogger("testLogger")
    settingsParser = SlicerSettingsParser(testLogger)

    slicerSettings = settingsParser.extractSlicerSettings(gcodeForParsing, ";(.*)=(.*)")
    assert slicerSettings.settingsAsText
    assert 245 == len(slicerSettings.settingsAsDict)
    assert "Printer Settings → Extruder 1" in StringUtils.to_native_str(
        slicerSettings.settingsAsText
    )
    assert "80°, I'm printing at 40°" in StringUtils.to_native_str(
        slicerSettings.settingsAsText
    )

    gcodeForParsing = os.path.join(FIXTURES, "CURA_schieberdeckel2.gcode")
    slicerSettings = settingsParser.extractSlicerSettings(gcodeForParsing, ";(.*)=(.*)")
    assert slicerSettings.settingsAsText
    assert 4 == len(slicerSettings.settingsAsDict)
    assert "Cura" in slicerSettings.settingsAsText
    assert "bottom_layers" in slicerSettings.settingsAsText

    print(" Test passed")
    pass


def test_slicerexpresions():
    testLogger = logging.getLogger("testLogger")
    settingsParser = SlicerSettingsParser(testLogger)
    settingsParser._parseSlicerExpressions(";(.*)=(.*)\n;   (.*),(.*)")


@pytest.mark.parametrize(
    "content, lines",
    [
        # An empty piece follows the last line break. It is not the end yet.
        (b"a\n\nb\n", [b"", b"b\n", b"\n", b"a\n"]),
        (b"a\n\nb", [b"b", b"\n", b"a\n"]),
        (b"\n", [b""]),
        (b"", []),
    ],
)
def test_readingBackwardsEndsWithNone(content, lines):
    settingsParser = SlicerSettingsParser(logging.getLogger("testLogger"))
    fileHandle = io.BytesIO(content)
    fileHandle.seek(0, os.SEEK_END)

    for line in lines:
        assert settingsParser.nextReversedLine(fileHandle, 0) == line
    assert settingsParser.nextReversedLine(fileHandle, 0) is None


def test_readingBackwardsStopsAtWhatWasRead():
    settingsParser = SlicerSettingsParser(logging.getLogger("testLogger"))
    fileHandle = io.BytesIO(b"top\nbottom\n")
    fileHandle.seek(len(b"top\n"))

    assert settingsParser.nextReversedLine(fileHandle, len(b"top\n")) is None


@pytest.mark.parametrize("lineBreak", ["\n", "\r\n"])
@pytest.mark.parametrize("emptyLinesAtTheEnd", [0, 1, 3])
def test_settingsAtTheEndAreFound(lineBreak, emptyLinesAtTheEnd):
    lines = ["G1 X%d" % number for number in range(30)] + ["; layer_height = 0.16"]
    content = lineBreak.join(lines) + lineBreak * emptyLinesAtTheEnd
    settingsParser = SlicerSettingsParser(logging.getLogger("testLogger"))

    slicerSettings = settingsParser.extractSlicerSettingsFromHandle(
        io.BytesIO(content.encode("utf-8")), ";(.*)=(.*)"
    )

    assert slicerSettings.settingsAsDict == {"layer_height": "0.16"}


if __name__ == "__main__":
    print("Start SlicerSettingsParser Test")
    # test_parseSettings()
    # test_slicerexpresions()
    print("Finished")
