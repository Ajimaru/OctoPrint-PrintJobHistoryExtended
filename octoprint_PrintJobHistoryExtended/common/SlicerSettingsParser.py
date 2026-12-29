"""Extract slicer settings from the comments of a G-code file."""

import logging
import os
import re

MAX_GCODE_LINES_BEFORE_STOP_READING = 10
LINE_RESULT_GCODE = "LR:gcode"
LINE_RESULT_SETTINGS = "LR:settings"
LINE_RESULT_OTHERS = "LR:others"

# "; thumbnail begin 220x124 5432", "; thumbnail_JPG end"
THUMBNAIL_MARKER = re.compile(r";\s*thumbnail\w*\s+(begin|end)\b", re.IGNORECASE)


# Model of Slicer Settings
class SlicerSettings:
    """Extracted slicer settings, as text and as key/value dict."""

    def __init__(self):
        self.settingsAsText = ""
        self.settingsAsDict = dict()

    def isKeyAlreadyExtracted(self, key):
        """Return whether a setting key was already extracted."""
        return key in self.settingsAsDict

    def addKeyValueSetting(self, key, value):
        """Store a setting value."""
        self.settingsAsDict.update({key: value})

    def addKeyValueSettingsAsText(self, settingsText):
        """Append text to the settings text."""
        self.settingsAsText += settingsText


###########################################################
# Parse reads all 'key = values' out of the gcode file
# - It reads the top and the bottom
# - It reads till a block of gcode-commands will be detected
# - No overlappig between the top-block and the bottom-block
# - Embedded preview images are skipped, their base64 lines can look like settings
class SlicerSettingsParser:
    """Parse slicer settings from the head and tail comments of a G-code file."""

    def __init__(self, parentLogger):
        self._logger = logging.getLogger(
            parentLogger.name + "." + self.__class__.__name__
        )
        # self._logger.setLevel(logging.DEBUG)
        self._allSlicerPatterns = []
        self._insideThumbnail = False
        self._readingBackwards = False

    def extractSlicerSettings(self, gcodeFilePath, slicerSettingsExpressions):
        """Extract the slicer settings matching the expressions from a G-code file."""
        with open(gcodeFilePath, "rb") as fileHandle:
            return self.extractSlicerSettingsFromHandle(
                fileHandle, slicerSettingsExpressions
            )

    # Same as extractSlicerSettings, for an open binary handle that supports seek()
    def extractSlicerSettingsFromHandle(self, fileHandle, slicerSettingsExpressions):
        """Extract the slicer settings matching the expressions from an open G-code
        file.
        """

        self._logger.info("Start parsing Slicer-Settings")
        # parse slicer-expressions
        # Read the file from top
        # Read the file from bottom
        # read key-value

        self._parseSlicerExpressions(slicerSettingsExpressions)
        # - Make sure that the top-region is not overlappig with bottom region
        # - Stop reading after you read a defined amount of gcode continuously (no
        #   interruption -> gcode-block)
        slicerSettings = SlicerSettings()

        lastLineResult = None  # type of line
        gcodeCount = 0
        readingOrder = 0  # 0=forward; 1=reverse 2++=finished
        reverseReadinStarted = False
        lastTopFilePosition = (
            0  # needed for overlapping detection of top-region and bottom-region
        )
        lineNumber = 0
        self._insideThumbnail = False
        self._readingBackwards = False
        while True:
            if readingOrder == 0:
                # Forward reading
                line = fileHandle.readline()
                isEndReached = line == b""
                lastTopFilePosition = fileHandle.tell()
                lineNumber += 1
            else:
                # Reverse reading
                # Jump to the end
                if reverseReadinStarted == False:
                    fileHandle.seek(0, os.SEEK_END)
                    reverseReadinStarted = True
                    lineNumber = 0
                    gcodeCount = 0
                    self._insideThumbnail = False
                    self._readingBackwards = True
                line = self.nextReversedLine(fileHandle, lastTopFilePosition)
                isEndReached = line is None
                lineNumber += 1

            if isEndReached:
                readingOrder += 1

                if readingOrder == 1:
                    lineNumber = 0
                    continue
                else:
                    # finally top/Bottom reading is done
                    break

            lineResult = self._processLine(
                line.decode("utf-8", errors="replace"), slicerSettings
            )
            # print(lineResult)
            if lineResult == LINE_RESULT_GCODE:
                gcodeCount += 1
                if lastLineResult == LINE_RESULT_GCODE:
                    if gcodeCount >= MAX_GCODE_LINES_BEFORE_STOP_READING:
                        # forward reading finished, switch to reverse
                        if reverseReadinStarted == True:
                            # finally top/Bottom reading is done
                            break
                        readingOrder += 1
                        continue
            else:
                gcodeCount = 0
            lastLineResult = lineResult

            pass
        self._logger.debug(" Slicer-Settings:")
        self._logger.debug(slicerSettings.settingsAsDict)
        self._logger.info("Finished parsing Slicer-Settings")
        return slicerSettings

    # Process a Single-Line
    def _processLine(self, line, slicerSettings):
        # print(line)
        if line == None or line == "":
            # EMPTY
            return LINE_RESULT_OTHERS

        line = line.lstrip()
        if len(line) == 0:
            # EMPTY
            return LINE_RESULT_OTHERS

        if line[0] == ";":
            thumbnailMarker = THUMBNAIL_MARKER.match(line)
            if thumbnailMarker:
                # Read backwards, a preview image starts with its last line.
                firstMarker = "end" if self._readingBackwards else "begin"
                self._insideThumbnail = thumbnailMarker.group(1).lower() == firstMarker
                return LINE_RESULT_OTHERS
            if self._insideThumbnail:
                return LINE_RESULT_OTHERS

            # special comments will be take (no = present)
            if "enerated" in line:
                key = "generated by"
                value = line[1:]
                slicerSettings.addKeyValueSetting(key, value)
                slicerSettings.addKeyValueSettingsAsText(line)
                return LINE_RESULT_SETTINGS
            # Cura put JSON fragments to SETTINGS2_ comments -> ignore it
            if ";SETTING_" in line:
                return LINE_RESULT_OTHERS

            # KeyValue extraction
            # ;   (.*),(.*)
            # ;(.*)=(.*)
            for slicerPattern in self._allSlicerPatterns:
                matched = slicerPattern.match(line)
                if matched:
                    # if ('=' in line):
                    # 	keyValue = line.split('=', 1) # 1 == only the first =
                    # 	key = keyValue[0].strip()
                    # 	value = keyValue[1].strip()
                    key = str(matched.group(1)).strip()
                    value = str(matched.group(2)).strip()
                    if slicerSettings.isKeyAlreadyExtracted(key) == False:
                        slicerSettings.addKeyValueSetting(key, value)
                        slicerSettings.addKeyValueSettingsAsText(line)
                    return LINE_RESULT_SETTINGS

            return LINE_RESULT_OTHERS

        # Must be a gcode. A preview image without its other marker ends here.
        self._insideThumbnail = False
        return LINE_RESULT_GCODE

    def nextReversedLine(self, fileHandle, lastTopFilePosition):
        """Read the line before the current position, for reading the file backwards.

        Returns:
            The line as bytes, empty for what follows the last line break of the file.
            None at the start of the file or at ``lastTopFilePosition``.
        """
        line = b""

        filePosition = fileHandle.tell()
        if filePosition <= 0:
            return None
        if filePosition <= lastTopFilePosition:
            self._logger.debug(
                "We reached the already parsed top-region during reverse-parsing"
            )
            return None

        while filePosition >= 0:
            fileHandle.seek(filePosition)
            current_byte = fileHandle.read(1)
            line += current_byte

            if filePosition == 0:
                line = line[::-1]
                fileHandle.seek(0)
                break

            fileHandle.seek(filePosition - 1)
            next_byte = fileHandle.read(1)
            if next_byte == b"\n":
                line = line[::-1]
                fileHandle.seek(filePosition - 1)
                break
            filePosition -= 1

        return line

    def _parseSlicerExpressions(self, slicerSettingsExpressions):
        self._allSlicerPatterns = []
        # slicerSettingsExpressions = ;(.*)=(.*)\n;   (.*),(.*)
        lines = slicerSettingsExpressions.split("\n")
        try:
            for line in lines:
                if len(line.strip()) == 0:
                    continue
                slicerExpression = re.compile(line)
                self._allSlicerPatterns.append(slicerExpression)
        except (ValueError, RuntimeError) as error:
            self._logger.exception("" + str(error))
        pass
