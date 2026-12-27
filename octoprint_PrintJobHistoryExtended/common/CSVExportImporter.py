"""Export print jobs to CSV and import them back.

Each column has a formatter/parser that turns a model field into CSV text and
parses it back into the model.
"""

import csv
import datetime
import io
import math
import os
import re

from octoprint_PrintJobHistoryExtended.common import StringUtils
from octoprint_PrintJobHistoryExtended.models.CostModel import (
    CostModel,
    costParts,
    sumOfCostParts,
)
from octoprint_PrintJobHistoryExtended.models.FilamentModel import FilamentModel
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel
from octoprint_PrintJobHistoryExtended.models.TemperatureModel import TemperatureModel

# Export writes ISO 8601, which spreadsheets read the same way in every locale.
FORMAT_DATETIME = "%Y-%m-%d %H:%M:%S"
# Exports before ISO 8601 used dd.mm.yyyy; the import still reads them.
FORMAT_LEGACY_DATETIME = "%d.%m.%Y %H:%M"
FORMAT_LEGACY_DATE = "%d.%m.%Y"
ISO_DATE_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}")

NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", re.ASCII)

COLUMN_INSTANCE = "Instance"
COLUMN_USER = "User"
COLUMN_PRINT_RESULT = "Print result [success canceled failed]"
COLUMN_START_DATETIME = "Start Datetime [yyyy-mm-dd hh:mm:ss]"
COLUMN_END_DATETIME = "End Datetime [yyyy-mm-dd hh:mm:ss]"
COLUMN_DURATION = "Duration"
COLUMN_FILE_NAME = "File Name"
COLUMN_FILE_PATH = "File Path"
COLUMN_FILE_SIZE = "File Size [bytes]"
COLUMN_LAYERS = "Layers [current / total]"
COLUMN_HEIGHT = "Height [current / total]"
COLUMN_NOTE = "Note"
COLUMN_TEMPERATURES = "Temperatures [bed:temp toolX:temp]"
COLUMN_SPOOL_VENDOR = "Spool Vendor"
COLUMN_SPOOL_NAME = "Spool Name"
COLUMN_MATERIAL = "Material"
COLUMN_DIAMETER = "Diameter [mm]"
COLUMN_DENSITY = "Density [g/cm3]"
COLUMN_USED_LENGTH = "Used Length [mm]"
COLUMN_CALCULATED_LENGTH = "Calculated Length [mm]"
COLUMN_USED_WEIGHT = "Used Weight [g]"
COLUMN_USED_FILAMENT_COSTS = "Used Filament Cost"

COLUMN_ESTIMATED_FILAMENT_COSTS = "Estimated Filament Cost"
COLUMN_ESTIMATED_ELECTRICITY_COSTS = "Estimated Electricity Cost"
COLUMN_ESTIMATED_PRINTER_COSTS = "Estimated Printer Cost"
COLUMN_SPARE_PARTS_COSTS = "Spare Parts Cost"
COLUMN_OTHER_COSTS = "Other Cost [label:value]"

MAX_REPORTED_ERRORS = 50


def N_(text):
    """Mark a text for the translation catalog; the template translates it."""
    return text


##########################################################################################
class CSVColumn:
    """A CSV column: model field, label, description and its formatter/parser."""

    fieldName = ""
    columnLabel = ""
    description = ""
    formattorParser = None

    def __init__(self, fieldName, columnLabel, description, formattorParser):
        self.fieldName = fieldName
        self.columnLabel = columnLabel
        self.description = description
        self.formattorParser = formattorParser

    def getCSV(self, printJobModel):
        """Return the column value of a print job as CSV text."""
        columnValue = self.formattorParser.formatValue(printJobModel, self.fieldName)

        columnValue = StringUtils.to_native_str(columnValue)

        return columnValue

    def parseAndAssignFieldValue(
        self, fieldValue, printJobModel, errorCollection, lineNumber
    ):
        """Parse a CSV value and assign it to the print job; errors go to the
        collection.
        """
        try:
            self.formattorParser.parseAndAssignFieldValue(
                self.columnLabel,
                self.fieldName,
                fieldValue,
                printJobModel,
                errorCollection,
                lineNumber,
            )
        except ValueError as e:
            _addRowError(errorCollection, lineNumber, self.columnLabel + ": " + str(e))


def _addRowError(errorCollection, lineNumber, message):
    errorCollection.append("[" + str(lineNumber) + "] " + message)


def _hasNoValue(fieldValue):
    return fieldValue is None or fieldValue.strip() in ("", "-")


def _parseNumber(text):
    """The number in a CSV cell; ValueError, with the reason, for anything else."""
    text = text.strip()
    number = float(text) if NUMBER.fullmatch(text) else math.nan
    if not math.isfinite(number):
        message = "'" + text + "' is not a number"
        if "," in text:
            message += " (use a point as decimal separator)"
        raise ValueError(message)
    return number


################################################################ ALL FORMATTOR AND PARSERS


class DefaultCSVFormattorParser:
    """Formatter/parser for plain text fields."""

    def formatValue(self, printJob, fieldName):
        """Return the field of a print job as CSV text, or "-" if it is missing."""
        value = getattr(printJob, fieldName, None)
        if value is None:
            return "-"
        if not isinstance(value, (int, float, str)):
            return "#"  # workaround to identify not correct mapped values
        # The note editor ends every text with a line break.
        return StringUtils.to_native_str(value).rstrip("\n") or "-"

    def parseAndAssignFieldValue(
        self,
        fieldLabel,
        fieldName,
        fieldValue,
        printJobModel,
        errorCollection,
        lineNumber,
    ):
        """Set the field of the print job to the text of a CSV cell as it is."""
        if _hasNoValue(fieldValue):
            return
        setattr(printJobModel, fieldName, fieldValue)


class WholeNumberCSVFormattorParser(DefaultCSVFormattorParser):
    """Formatter/parser for whole numbers."""

    def parseAndAssignFieldValue(
        self,
        fieldLabel,
        fieldName,
        fieldValue,
        printJobModel,
        errorCollection,
        lineNumber,
    ):
        """Parse a CSV value and set the field of the print job.

        Raises:
            ValueError: It is no whole number.
        """
        if _hasNoValue(fieldValue):
            return
        number = _parseNumber(fieldValue)
        if number != int(number):
            raise ValueError("'" + fieldValue.strip() + "' is not a whole number")
        setattr(printJobModel, fieldName, int(number))


class PrintStatusCSVFormattorParser(DefaultCSVFormattorParser):
    """Formatter/parser for the print status field."""

    RESULTS = ("success", "canceled", "failed")
    # Numbers of old versions.
    RESULTS_BY_NUMBER = {"0": "canceled", "1": "success", "2": "failed"}

    def parseAndAssignFieldValue(
        self,
        fieldLabel,
        fieldName,
        fieldValue,
        printJobModel,
        errorCollection,
        lineNumber,
    ):
        """Parse a CSV value and set the field of the print job.

        Raises:
            ValueError: It is no result of a print.
        """
        if _hasNoValue(fieldValue):
            return
        result = fieldValue.strip().lower()
        result = self.RESULTS_BY_NUMBER.get(result, result)
        if result not in self.RESULTS:
            raise ValueError(
                "'" + fieldValue.strip() + "' is not success, canceled or failed"
            )
        setattr(printJobModel, fieldName, result)


def parseCSVDateTime(text):
    """Parse a CSV date or timestamp into a datetime.

    Reads ISO 8601 (``2019-12-19 10:07:33``, also with ``T`` or without seconds) and the
    older ``19.12.2019 10:07`` / ``19.12.2019``. A date alone means midnight, a time zone
    is converted to local time.
    """
    text = text.strip()
    if ISO_DATE_PREFIX.match(text):
        value = datetime.datetime.fromisoformat(text)
        if value.tzinfo is not None:
            value = value.astimezone().replace(tzinfo=None)
        return value
    if ":" in text:
        return datetime.datetime.strptime(text, FORMAT_LEGACY_DATETIME)
    return datetime.datetime.strptime(text, FORMAT_LEGACY_DATE)


class DateTimeCSVFormattorParser:
    """Formatter/parser for date and time fields."""

    def formatValue(self, printJob, fieldName):
        """Return the field of a print job as CSV text, or "-" if it is missing."""
        value = getattr(printJob, fieldName, None)
        if value is None or "" == value:
            return "-"
        return value.strftime(FORMAT_DATETIME)

    def parseAndAssignFieldValue(
        self,
        fieldLabel,
        fieldName,
        fieldValue,
        printJobModel,
        errorCollection,
        lineNumber,
    ):
        """Parse a CSV value and set the field of the print job.

        Raises:
            ValueError: It is no date in a known format.
        """
        if _hasNoValue(fieldValue):
            return
        try:
            value = parseCSVDateTime(fieldValue)
        except (ValueError, OverflowError):
            raise ValueError(
                "'" + fieldValue.strip() + "' is not a date like 2026-01-31 14:30:00"
            ) from None
        setattr(printJobModel, fieldName, value)


class DurationCSVFormattorParser:
    """Formatter/parser for durations."""

    def formatValue(self, printJob, fieldName):
        """Return the field of a print job as CSV text, or "-" if it is missing."""
        return StringUtils.secondsToText(getattr(printJob, fieldName, None)) or "-"

    def parseAndAssignFieldValue(
        self,
        fieldLabel,
        fieldName,
        fieldValue,
        printJobModel,
        errorCollection,
        lineNumber,
    ):
        """Parse a CSV value and set the field of the print job, in seconds.

        Raises:
            ValueError: It is no duration.
        """
        if _hasNoValue(fieldValue):
            return
        seconds = StringUtils.durationToSeconds(fieldValue)
        if seconds is None:
            raise ValueError(
                "'"
                + fieldValue.strip()
                + "' is not a duration like 1d2h3m4s, 2h3m or 3600 (seconds)"
            )
        setattr(printJobModel, fieldName, seconds)


class TemperaturCSVFormattorParser:
    """Formatter/parser for the bed and tool temperatures (``sensor:value`` pairs)."""

    # One "sensor:value" pair per sensor, as the export writes them: any number, in any
    # order, "-" for a temperature the printer did not report.
    tempPairPattern = re.compile(
        r"([A-Za-z][A-Za-z0-9_]*):(-|[0-9]+(?:\.[0-9]*)?|\.[0-9]+)"
    )

    def formatValue(self, printJob, fieldName):
        """Return the field of a print job as CSV text, or "-" if it is missing."""
        temperatures = getattr(printJob, fieldName, None)
        if temperatures is None:
            temperatures = printJob.getTemperatureModels()

        tempValue = ""
        for temperature in temperatures:
            sensorValue = str(temperature.sensorValue).strip() or "-"
            tempValue += temperature.sensorName + ":" + sensorValue + " "
        return tempValue or "-"

    def parseAndAssignFieldValue(
        self,
        fieldLabel,
        fieldName,
        fieldValue,
        printJobModel,
        errorCollection,
        lineNumber,
    ):
        """Parse a CSV value and set the field of the print job.

        Parse errors are added to ``errorCollection`` with the line number.
        """
        if _hasNoValue(fieldValue):
            return
        temperatures = []
        for pair in fieldValue.split():
            matched = self.tempPairPattern.fullmatch(pair)
            if matched is None:
                _addRowError(
                    errorCollection,
                    lineNumber,
                    "Wrong temperature format. Allowed: 'bed:60.0 tool0:200.0'",
                )
                return
            value = matched.group(2)
            temperatures.append(
                (matched.group(1), value if value == "-" else float(value))
            )

        for sensorName, sensorValue in temperatures:
            tempModel = TemperatureModel()
            tempModel.sensorName = sensorName
            tempModel.sensorValue = sensorValue
            printJobModel.addTemperatureModel(tempModel)


class FilamentCSVFormattorParser:
    """Formatter/parser for filament fields of the total filament model."""

    ROUNDED_FIELDS = ("usedLength", "calculatedLength", "usedWeight")
    TEXT_FIELDS = ("vendor", "spoolName", "material")

    def formatValue(self, printJob, fieldName):
        """Return the field of a print job as CSV text, or "-" if it is missing."""

        # only support for total model
        totalFilamentModel = printJob.getFilamentModelByToolId("total")
        value = getattr(totalFilamentModel, fieldName, None)
        if value is None or "" == value:
            return "-"
        if fieldName in self.ROUNDED_FIELDS and value != "-":
            return StringUtils.formatFloatSave(
                StringUtils.FLOAT_DEFAULT_FORMAT, value, "-"
            )
        return value

    def parseAndAssignFieldValue(
        self,
        fieldLabel,
        fieldName,
        fieldValue,
        printJobModel,
        errorCollection,
        lineNumber,
    ):
        """Parse a CSV value and set the field of the total filament model.

        Raises:
            ValueError: It is no number, where one is needed.
        """
        if _hasNoValue(fieldValue):
            return
        if fieldName not in self.TEXT_FIELDS:
            fieldValue = _parseNumber(fieldValue)

        filamentModel = printJobModel.getFilamentModelByToolId("total")
        if filamentModel is None:
            filamentModel = FilamentModel()
            filamentModel.toolId = "total"
            printJobModel.addFilamentModel(filamentModel)
        setattr(filamentModel, fieldName, fieldValue)


class CostsCSVFormattorParser:
    """Formatter/parser for cost fields."""

    def formatValue(self, printJob, fieldName):
        """Return the field of a print job as CSV text, or "-" if it is missing."""

        costModel = printJob.getCosts()
        value = getattr(costModel, fieldName, None)
        if value is None or "" == value:
            return "-"
        value = StringUtils.formatFloatSave(StringUtils.FLOAT_DEFAULT_FORMAT, value, "-")
        if "otherCost" == fieldName and value != "-":
            value = (costModel.otherCostLabel or "").strip() + ":" + value
        return value

    def parseAndAssignFieldValue(
        self,
        fieldLabel,
        fieldName,
        fieldValue,
        printJobModel,
        errorCollection,
        lineNumber,
    ):
        """Parse a CSV value and set the field of the cost model.

        Raises:
            ValueError: It is no number, or the other cost has no label:value.
        """
        if _hasNoValue(fieldValue):
            return

        label = None
        if "otherCost" == fieldName:
            # The label may contain a colon itself.
            label, colon, fieldValue = fieldValue.rpartition(":")
            if not colon:
                raise ValueError("'" + fieldValue.strip() + "' is not label:value")
        cost = _parseNumber(fieldValue)

        costModel = printJobModel.getCosts()
        if costModel is None:
            costModel = CostModel()
            costModel.withDefaultSpoolValues = True
            printJobModel.setCosts(costModel)
        setattr(costModel, fieldName, cost)
        if "otherCost" == fieldName:
            costModel.otherCostLabel = label.strip() or None


##########################################################################################
_TEXT = DefaultCSVFormattorParser()
_WHOLE_NUMBER = WholeNumberCSVFormattorParser()
_DATE_TIME = DateTimeCSVFormattorParser()
_FILAMENT = FilamentCSVFormattorParser()
_COSTS = CostsCSVFormattorParser()

## ALL COLUMNS WITH THEIR PARSER/EXPORTER, in the order of the file
ALL_COLUMNS = {
    label: CSVColumn(fieldName, label, description, formattorParser)
    for label, fieldName, formattorParser, description in (
        (
            COLUMN_INSTANCE,
            "instanceName",
            _TEXT,
            N_("name of the OctoPrint instance, this one if empty"),
        ),
        (COLUMN_USER, "userName", _TEXT, ""),
        (COLUMN_PRINT_RESULT, "printStatusResult", PrintStatusCSVFormattorParser(), ""),
        (COLUMN_START_DATETIME, "printStartDateTime", _DATE_TIME, ""),
        (COLUMN_END_DATETIME, "printEndDateTime", _DATE_TIME, ""),
        (
            COLUMN_DURATION,
            "duration",
            DurationCSVFormattorParser(),
            N_("like 1d2h3m4s or 2h3m, or in seconds; - if unknown"),
        ),
        (COLUMN_FILE_NAME, "fileName", _TEXT, ""),
        (COLUMN_FILE_PATH, "filePathName", _TEXT, N_("folder and file name")),
        (COLUMN_FILE_SIZE, "fileSize", _WHOLE_NUMBER, N_("whole number")),
        (COLUMN_LAYERS, "printedLayers", _TEXT, N_("like 240 / 240")),
        (COLUMN_HEIGHT, "printedHeight", _TEXT, N_("like 48.0 / 48.0")),
        (COLUMN_NOTE, "noteText", _TEXT, N_("plain text")),
        (
            COLUMN_TEMPERATURES,
            "allTemperatures",
            TemperaturCSVFormattorParser(),
            N_("like bed:60.0 tool0:215.0"),
        ),
        (COLUMN_SPOOL_VENDOR, "vendor", _FILAMENT, ""),
        (COLUMN_SPOOL_NAME, "spoolName", _FILAMENT, ""),
        (COLUMN_MATERIAL, "material", _FILAMENT, ""),
        (COLUMN_DIAMETER, "diameter", _FILAMENT, ""),
        (COLUMN_DENSITY, "density", _FILAMENT, ""),
        (COLUMN_USED_LENGTH, "usedLength", _FILAMENT, N_("all tools together")),
        (
            COLUMN_CALCULATED_LENGTH,
            "calculatedLength",
            _FILAMENT,
            N_("all tools together"),
        ),
        (COLUMN_USED_WEIGHT, "usedWeight", _FILAMENT, N_("all tools together")),
        (COLUMN_USED_FILAMENT_COSTS, "usedCost", _FILAMENT, N_("all tools together")),
        (COLUMN_ESTIMATED_FILAMENT_COSTS, "filamentCost", _COSTS, ""),
        (COLUMN_ESTIMATED_ELECTRICITY_COSTS, "electricityCost", _COSTS, ""),
        (COLUMN_ESTIMATED_PRINTER_COSTS, "printerCost", _COSTS, ""),
        (COLUMN_SPARE_PARTS_COSTS, "sparePartsCost", _COSTS, ""),
        (COLUMN_OTHER_COSTS, "otherCost", _COSTS, N_("like Delivery:2.50")),
    )
}

## CSV HEADER-ORDER
ALL_COLUMNS_SORTED = list(ALL_COLUMNS)

## OLD HEADER NAMES THE IMPORT STILL ACCEPTS
LEGACY_COLUMN_NAMES = {
    "Start Datetime [dd.mm.yyyy hh:mm]": COLUMN_START_DATETIME,
    "End Datetime [dd.mm.yyyy hh:mm]": COLUMN_END_DATETIME,
    "Start Datetime [yyyy-mm-dd hh:mm]": COLUMN_START_DATETIME,
    "End Datetime [yyyy-mm-dd hh:mm]": COLUMN_END_DATETIME,
}

mandatoryFieldNames = [
    COLUMN_PRINT_RESULT,
    COLUMN_START_DATETIME,
    COLUMN_DURATION,
    COLUMN_FILE_NAME,
]
# The duration of a job may be unknown, then the export writes "-".
MANDATORY_VALUES = [name for name in mandatoryFieldNames if name != COLUMN_DURATION]


def columnList():
    """Return the columns for the settings: label, mandatory, description."""
    return [
        {
            "label": label,
            "mandatory": label in mandatoryFieldNames,
            "description": column.description,
        }
        for label, column in ALL_COLUMNS.items()
    ]


######################################################################### -> EXPORT TO CSV


def _toCSVLine(values):
    line = io.StringIO()
    csv.writer(line, quoting=csv.QUOTE_ALL, lineterminator="\n").writerow(values)
    return line.getvalue()


def transform2CSV(allJobsDict):
    """Return the given print jobs as CSV text, header line first."""
    yield _toCSVLine(ALL_COLUMNS)

    for job in allJobsDict:
        yield _toCSVLine([column.getCSV(job) for column in ALL_COLUMNS.values()])


############################################################################ -> IMPORT CSV


def _readHeader(row, errorCollection, lineNumber):
    # The columns by their position in the file. Unknown ones are left out.
    columnOrderInFile = {}
    for columnIndex, label in enumerate(row):
        label = label.strip()
        column = ALL_COLUMNS.get(LEGACY_COLUMN_NAMES.get(label, label))
        if column is None:
            continue
        if column in columnOrderInFile.values():
            _addRowError(
                errorCollection,
                lineNumber,
                "The column '" + column.columnLabel + "' appears more than once.",
            )
        columnOrderInFile[columnIndex] = column

    if not columnOrderInFile and any(";" in label or "\t" in label for label in row):
        _addDelimiterError(errorCollection, lineNumber)
    foundLabels = [column.columnLabel for column in columnOrderInFile.values()]
    for label in mandatoryFieldNames:
        if label not in foundLabels:
            _addRowError(
                errorCollection,
                lineNumber,
                "The mandatory column '" + label + "' is missing.",
            )
    return columnOrderInFile


def _addDelimiterError(errorCollection, lineNumber):
    _addRowError(
        errorCollection, lineNumber, "The columns have to be separated by commas."
    )


def _readPrintJob(row, headerLength, columnOrderInFile, errorCollection, lineNumber):
    if any(cell.strip() for cell in row[headerLength:]):
        _addRowError(
            errorCollection, lineNumber, "more cells than the header has columns"
        )
        return None
    printJobModel = PrintJobModel()
    for columnIndex, column in columnOrderInFile.items():
        value = row[columnIndex] if columnIndex < len(row) else ""
        if _hasNoValue(value) and column.columnLabel in MANDATORY_VALUES:
            _addRowError(
                errorCollection, lineNumber, column.columnLabel + ": a value is needed"
            )
            continue
        column.parseAndAssignFieldValue(value, printJobModel, errorCollection, lineNumber)

    costModel = printJobModel.getCosts()
    if costModel is not None and any(part is not None for part in costParts(costModel)):
        costModel.totalCosts = sumOfCostParts(costModel)
    return printJobModel


def _readPrintJobs(csvFile, updateParsingStatus, errorCollection):
    csvReader = csv.reader(csvFile, delimiter=",", strict=True)
    result = []
    headerLength = None
    columnOrderInFile = {}
    while True:
        # A cell may span several lines: name the one the row starts on.
        lineNumber = csvReader.line_num + 1
        try:
            row = next(csvReader)
        except StopIteration:
            break
        except csv.Error as e:
            _addRowError(errorCollection, lineNumber, "no valid CSV (" + str(e) + ")")
            if headerLength is None:
                _addDelimiterError(errorCollection, lineNumber)
                break
            continue
        if not any(cell.strip() for cell in row):
            continue
        updateParsingStatus(str(lineNumber))

        if headerLength is None:
            headerLength = len(row)
            columnOrderInFile = _readHeader(row, errorCollection, lineNumber)
            if errorCollection:
                break
        else:
            result.append(
                _readPrintJob(
                    row, headerLength, columnOrderInFile, errorCollection, lineNumber
                )
            )
    return result


def parseCSV(
    csvFile4Import, updateParsingStatus, errorCollection, logger, deleteAfterParsing=True
):
    """Parse a CSV file into print job models, none of them if a row is wrong.

    Args:
        csvFile4Import: Path of the CSV file.
        updateParsingStatus: Callback that reports the progress.
        errorCollection: List that collects parse errors.
        logger: Logger.
        deleteAfterParsing: Delete the file when done.
    """

    result = list()  # List with printJobModels
    try:
        with open(csvFile4Import, encoding="utf-8-sig", newline="") as csv_file:
            result = _readPrintJobs(csv_file, updateParsingStatus, errorCollection)
    except UnicodeDecodeError:
        errorCollection[:] = [
            "The file is not UTF-8 encoded. Save it as CSV UTF-8 and try again."
        ]
    except Exception:
        # the exception names the path of the uploaded temp file
        logger.exception("The CSV file could not be read")
        errorCollection[:] = [
            "The CSV file could not be read. See octoprint.log for details."
        ]
    finally:
        if deleteAfterParsing:
            logger.info("Removing uploaded csv temp-file")
            try:
                os.remove(csvFile4Import)
            except Exception:
                pass

    if errorCollection:
        logger.error("CSV file not imported, %s error(s) found", len(errorCollection))
        surplus = len(errorCollection) - MAX_REPORTED_ERRORS
        if surplus > 0:
            errorCollection[MAX_REPORTED_ERRORS:] = ["... and " + str(surplus) + " more"]
        return []
    return result
