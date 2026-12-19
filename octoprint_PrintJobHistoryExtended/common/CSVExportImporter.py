"""Export print jobs to CSV and import them back.

Each column has a formatter/parser that turns a model field into CSV text and
parses it back into the model.
"""

import csv
import datetime
import os
import re

from octoprint_PrintJobHistoryExtended.common import StringUtils
from octoprint_PrintJobHistoryExtended.models.CostModel import CostModel
from octoprint_PrintJobHistoryExtended.models.FilamentModel import FilamentModel
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel
from octoprint_PrintJobHistoryExtended.models.TemperatureModel import TemperatureModel

# Export writes ISO 8601, which spreadsheets read the same way in every locale.
FORMAT_DATETIME = "%Y-%m-%d %H:%M"
# Exports before ISO 8601 used dd.mm.yyyy; the import still reads them.
FORMAT_LEGACY_DATETIME = "%d.%m.%Y %H:%M"
FORMAT_LEGACY_DATE = "%d.%m.%Y"
ISO_DATE_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}")

COLUMN_INSTANCE = "Instance"
COLUMN_USER = "User"
COLUMN_PRINT_RESULT = "Print result [success canceled failed]"
COLUMN_START_DATETIME = "Start Datetime [yyyy-mm-dd hh:mm]"
COLUMN_END_DATETIME = "End Datetime [yyyy-mm-dd hh:mm]"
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
        except Exception as e:
            errorMessage = str(e)
            errorMessage = re.sub(
                r"[^a-zA-Z0-9()]", " ", errorMessage
            )  # fix for: #32 'invalid literal for float(): 0.00 <k> '
            errorCollection.append(
                "["
                + str(lineNumber)
                + "]"
                + "Error parsing value '"
                + fieldValue
                + "' for field '"
                + self.columnLabel
                + "': "
                + errorMessage
            )


################################################################ ALL FORMATTOR AND PARSERS


class DefaultCSVFormattorParser:
    """Formatter/parser for plain text and number fields."""

    def formatValue(self, printJob, fieldName):
        """Return the field of a print job as CSV text, or "-" if it is missing."""
        if hasattr(printJob, fieldName) == False:
            return "-"
        valueToFormat = getattr(printJob, fieldName)

        adjustedValue = valueToFormat if valueToFormat is not None else "-"
        if (
            type(adjustedValue) is int
            or type(adjustedValue) is float
            or type(adjustedValue) is str
        ):
            adjustedValue = StringUtils.to_native_str(adjustedValue)
            adjustedValue = adjustedValue.replace("\n", " ").replace("\r", "")
        else:
            # print("BOOOOOOMMMMM!!!!!  "+str(type(adjustedValue)))
            adjustedValue = "#"  # workaround to identify not correct mapped values
        return adjustedValue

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
        if "" == fieldValue or "-" == fieldValue or fieldValue == None:
            # check if mandatory
            return
        setattr(printJobModel, fieldName, fieldValue)


class PrintStatusCSVFormattorParser:
    """Formatter/parser for the print status field."""

    def formatValue(self, printJob, fieldName):
        """Return the field of a print job as CSV text, or "-" if it is missing."""
        if hasattr(printJob, fieldName) == False:
            return "-"
        valueToFormat = getattr(printJob, fieldName)

        adjustedValue = valueToFormat if valueToFormat is not None else "-"
        if type(adjustedValue) is int or type(adjustedValue) is float:
            adjustedValue = StringUtils.to_native_str(adjustedValue)

        adjustedValue = adjustedValue.replace("\n", " ").replace("\r", "")

        return adjustedValue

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
        if "" == fieldValue or "-" == fieldValue or fieldValue == None:
            # check if mandatory
            return
        SUCCESS = "success"
        CANCELED = "canceled"
        FAILED = "failed"
        if SUCCESS == fieldValue or CANCELED == fieldValue or FAILED == fieldValue:
            setattr(printJobModel, fieldName, fieldValue)
        elif "0" == fieldValue:
            setattr(printJobModel, fieldName, CANCELED)
        elif "1" == fieldValue:
            setattr(printJobModel, fieldName, SUCCESS)
        elif "2" == fieldValue:
            setattr(printJobModel, fieldName, FAILED)
        else:
            errorCollection.append(
                "["
                + str(lineNumber)
                + "]"
                + " Wrong print job status type '"
                + fieldValue
                + "'. Allowed: '"
                + SUCCESS
                + "' or 1, '"
                + CANCELED
                + "' or 0, '"
                + FAILED
                + "' or 2"
            )
        pass


def parseCSVDateTime(text):
    """Parse a CSV date or timestamp into a datetime.

    Reads ISO 8601 (``2019-12-19 10:07``, also with ``T`` or seconds) and the
    older ``19.12.2019 10:07`` / ``19.12.2019``. A date alone means midnight.
    """
    text = text.strip()
    if ISO_DATE_PREFIX.match(text):
        return datetime.datetime.fromisoformat(text)
    if ":" in text:
        return datetime.datetime.strptime(text, FORMAT_LEGACY_DATETIME)
    return datetime.datetime.strptime(text, FORMAT_LEGACY_DATE)


class DateTimeCSVFormattorParser:
    """Formatter/parser for date and time fields."""

    def formatValue(self, printJob, fieldName):
        """Return the field of a print job as CSV text, or "-" if it is missing."""
        if hasattr(printJob, fieldName) == False:
            return "-"
        valueToFormat = getattr(printJob, fieldName)

        if valueToFormat is None or "" == valueToFormat:
            return "-"
        adjustedValue = valueToFormat.strftime(FORMAT_DATETIME)
        valueToFormat = adjustedValue
        return valueToFormat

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
        if "" == fieldValue or "-" == fieldValue or fieldValue == None:
            # check if mandatory
            return
        setattr(printJobModel, fieldName, parseCSVDateTime(fieldValue))


class DurationCSVFormattorParser:
    """Formatter/parser for durations."""

    def formatValue(self, printJob, fieldName):
        """Return the field of a print job as CSV text, or "-" if it is missing."""
        if hasattr(printJob, fieldName) == False:
            return "-"
        valueToFormat = getattr(printJob, fieldName)

        if valueToFormat is None or "" == valueToFormat:
            return "-"
        adjustedValue = StringUtils.secondsToText(valueToFormat)
        return adjustedValue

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
        if "" == fieldValue or "-" == fieldValue or fieldValue == None:
            # check if mandatory
            return
        try:
            if "." in fieldValue:
                # looks like timestamp in format 22.340769225993427
                durationInSeconds = int(fieldValue)
                setattr(printJobModel, fieldName, durationInSeconds)
                pass
            else:
                # looks like timestamp in format 1m3s
                durationInSeconds = StringUtils.durationToSeconds(fieldValue)
                setattr(printJobModel, fieldName, durationInSeconds)
                pass
        except Exception as e:
            errorMessage = str(e)
            errorCollection.append(
                "["
                + str(lineNumber)
                + "]"
                + " Error parsing value '"
                + fieldValue
                + "' for field '"
                + fieldName
                + "': "
                + errorMessage
            )
        pass


class TemperaturCSVFormattorParser:
    """Formatter/parser for the bed and tool temperatures (``sensor:value`` pairs)."""

    # One "sensor:value" pair per sensor, as the export writes them: any number, in any
    # order, "-" for a temperature the printer did not report.
    tempPairPattern = re.compile(
        r"([A-Za-z][A-Za-z0-9_]*):(-|[0-9]+(?:\.[0-9]*)?|\.[0-9]+)"
    )

    def formatValue(self, printJob, fieldName):
        """Return the field of a print job as CSV text, or "-" if it is missing."""
        if hasattr(printJob, fieldName) == False:
            return "-"

        valueToFormat = getattr(printJob, fieldName)

        if valueToFormat == None:
            valueToFormat = printJob.temperatures

        if valueToFormat is None:
            return "-"

        tempValue = ""
        for tempValues in valueToFormat:
            sensorName = tempValues.sensorName
            sensorValue = str(tempValues.sensorValue)
            tempValue = tempValue + sensorName + ":" + sensorValue + " "
        return tempValue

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

        if "" == fieldValue or "-" == fieldValue or fieldValue == None:
            # check if mandatory
            return
        temperatures = []
        for pair in fieldValue.split():
            matched = self.tempPairPattern.fullmatch(pair)
            if matched == None:
                temperatures = []
                break
            value = matched.group(2)
            temperatures.append(
                (matched.group(1), value if value == "-" else float(value))
            )

        if len(temperatures) == 0:
            errorCollection.append(
                "["
                + str(lineNumber)
                + "]"
                + " Wrong temperature format. Allowed: 'bed:60.0 tool0:200.0'"
            )
            return

        for sensorName, sensorValue in temperatures:
            tempModel = TemperatureModel()
            tempModel.sensorName = sensorName
            tempModel.sensorValue = sensorValue
            printJobModel.addTemperatureModel(tempModel)


class FilamentCSVFormattorParser:
    """Formatter/parser for filament fields of the total filament model."""

    def formatValue(self, printJob, fieldName):
        """Return the field of a print job as CSV text, or "-" if it is missing."""

        # only support for total model
        totalFilamentModel = printJob.getFilamentModelByToolId("total")
        if totalFilamentModel == None:
            return "-"
        if hasattr(totalFilamentModel, fieldName) == False:
            return "-"
        valueToFormat = getattr(totalFilamentModel, fieldName)

        if (
            "usedLength" == fieldName
            or "calculatedLength" == fieldName
            or "usedWeight" == fieldName
        ):
            if valueToFormat != None and valueToFormat != "" and valueToFormat != "-":
                valueToFormat = StringUtils.formatFloatSave(
                    StringUtils.FLOAT_DEFAULT_FORMAT, valueToFormat, "-"
                )

        if valueToFormat is None or "" == valueToFormat:
            return "-"

        return valueToFormat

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
        if "" == fieldValue or "-" == fieldValue or fieldValue == None:
            # check if mandatory
            return

        # allFilemanentModel  = printJobModel.getFilamentModels()
        filamanentModel = printJobModel.getFilamentModelByToolId("total")

        if filamanentModel == None:
            filamanentModel = FilamentModel()
            filamanentModel.toolId = "total"
            printJobModel.addFilamentModel(filamanentModel)

        if COLUMN_SPOOL_VENDOR == fieldLabel:
            filamanentModel.vendor = fieldValue
            pass
        elif COLUMN_SPOOL_NAME == fieldLabel:
            filamanentModel.spoolName = fieldValue
            pass
        elif COLUMN_MATERIAL == fieldLabel:
            filamanentModel.material = fieldValue
            pass
        elif COLUMN_DIAMETER == fieldLabel:
            filamanentModel.diameter = float(fieldValue)
            pass
        elif COLUMN_DENSITY == fieldLabel:
            filamanentModel.density = float(fieldValue)
            pass
        elif COLUMN_USED_LENGTH == fieldLabel:
            filamanentModel.usedLength = float(fieldValue)
            pass
        elif COLUMN_CALCULATED_LENGTH == fieldLabel:
            filamanentModel.calculatedLength = float(fieldValue)
            pass
        elif COLUMN_USED_WEIGHT == fieldLabel:
            filamanentModel.usedWeight = float(fieldValue)
            pass
        pass


class CostsCSVFormattorParser:
    """Formatter/parser for cost fields."""

    def formatValue(self, printJob, fieldName):
        """Return the field of a print job as CSV text, or "-" if it is missing."""

        costModel = printJob.getCosts()
        if costModel == None:
            return "-"

        if hasattr(costModel, fieldName) == False:
            return "-"

        valueToFormat = getattr(costModel, fieldName)

        if (
            "filamentCost" == fieldName
            or "electricityCost" == fieldName
            or "printerCost" == fieldName
            or "sparePartsCost" == fieldName
            or "otherCost" == fieldName
        ):
            if valueToFormat != None and valueToFormat != "" and valueToFormat != "-":
                valueToFormat = StringUtils.formatFloatSave(
                    StringUtils.FLOAT_DEFAULT_FORMAT, valueToFormat, "-"
                )
                if "otherCost" == fieldName:
                    otherCostLabel = ""
                    if StringUtils.isNotEmpty(costModel.otherCostLabel):
                        otherCostLabel = costModel.otherCostLabel
                    valueToFormat = otherCostLabel + ":" + valueToFormat

        if valueToFormat is None or "" == valueToFormat:
            return "-"

        return valueToFormat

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
        if "" == fieldValue or "-" == fieldValue or fieldValue == None:
            # check if mandatory
            return

        costModel = printJobModel.getCosts()
        if costModel == None:
            costModel = CostModel()
            costModel.withDefaultSpoolValues = True
            printJobModel.setCosts(costModel)
        #
        # COLUMN_ESTIMATED_FILAMENT_COSTS = "Estimated Filament Cost"
        # COLUMN_ESTIMATED_ELECTRICITY_COSTS = "Estimated Electricity Cost"
        # COLUMN_ESTIMATED_PRINTER_COSTS = "Estimated Printer Cost"
        # COLUMN_SPARE_PARTS_COSTS = "Spare Parts Cost"
        # COLUMN_OTHER_COSTS = "Other Cost [label:value]"

        if COLUMN_ESTIMATED_FILAMENT_COSTS == fieldLabel:
            costModel.filamentCost = float(fieldValue)
            pass
        elif COLUMN_ESTIMATED_ELECTRICITY_COSTS == fieldLabel:
            costModel.electricityCost = float(fieldValue)
            pass
        elif COLUMN_ESTIMATED_PRINTER_COSTS == fieldLabel:
            costModel.printerCost = float(fieldValue)
            pass
        elif COLUMN_SPARE_PARTS_COSTS == fieldLabel:
            costModel.sparePartsCost = float(fieldValue)
            pass
        elif COLUMN_OTHER_COSTS == fieldLabel:
            otherTokens = fieldValue.split(":")
            if len(otherTokens) != 2:
                errorCollection.append(
                    str(lineNumber) + ":Wrong format for 'Other Cost' need label:value"
                )
                pass
            label = otherTokens[0]
            value = otherTokens[1]
            costModel.otherCostLabel = label
            costModel.otherCost = float(value)
            pass
        pass


##########################################################################################
## CSV HEADER-ORDER
ALL_COLUMNS_SORTED = [
    COLUMN_INSTANCE,
    COLUMN_USER,
    COLUMN_PRINT_RESULT,
    COLUMN_START_DATETIME,
    COLUMN_END_DATETIME,
    COLUMN_DURATION,
    COLUMN_FILE_NAME,
    COLUMN_FILE_PATH,
    COLUMN_FILE_SIZE,
    COLUMN_LAYERS,
    COLUMN_HEIGHT,
    COLUMN_NOTE,
    COLUMN_TEMPERATURES,
    COLUMN_SPOOL_VENDOR,
    COLUMN_SPOOL_NAME,
    COLUMN_MATERIAL,
    COLUMN_DIAMETER,
    COLUMN_DENSITY,
    COLUMN_USED_LENGTH,
    COLUMN_CALCULATED_LENGTH,
    COLUMN_USED_WEIGHT,
    COLUMN_USED_FILAMENT_COSTS,
    COLUMN_ESTIMATED_FILAMENT_COSTS,
    COLUMN_ESTIMATED_ELECTRICITY_COSTS,
    COLUMN_ESTIMATED_PRINTER_COSTS,
    COLUMN_SPARE_PARTS_COSTS,
    COLUMN_OTHER_COSTS,
]

## ALL COLUMNS WITH THERE PARSER/EXPORTER
ALL_COLUMNS = {
    COLUMN_INSTANCE: CSVColumn(
        "instanceName", COLUMN_INSTANCE, "", DefaultCSVFormattorParser()
    ),
    COLUMN_USER: CSVColumn("userName", COLUMN_USER, "", DefaultCSVFormattorParser()),
    COLUMN_PRINT_RESULT: CSVColumn(
        "printStatusResult", COLUMN_PRINT_RESULT, "", PrintStatusCSVFormattorParser()
    ),
    COLUMN_START_DATETIME: CSVColumn(
        "printStartDateTime", COLUMN_START_DATETIME, "", DateTimeCSVFormattorParser()
    ),
    COLUMN_END_DATETIME: CSVColumn(
        "printEndDateTime", COLUMN_END_DATETIME, "", DateTimeCSVFormattorParser()
    ),
    COLUMN_DURATION: CSVColumn(
        "duration", COLUMN_DURATION, "", DurationCSVFormattorParser()
    ),
    COLUMN_FILE_NAME: CSVColumn(
        "fileName", COLUMN_FILE_NAME, "", DefaultCSVFormattorParser()
    ),
    COLUMN_FILE_PATH: CSVColumn(
        "filePathName", COLUMN_FILE_PATH, "", DefaultCSVFormattorParser()
    ),
    COLUMN_FILE_SIZE: CSVColumn(
        "fileSize", COLUMN_FILE_SIZE, "", DefaultCSVFormattorParser()
    ),
    COLUMN_LAYERS: CSVColumn(
        "printedLayers", COLUMN_LAYERS, "", DefaultCSVFormattorParser()
    ),
    COLUMN_HEIGHT: CSVColumn(
        "printedHeight", COLUMN_HEIGHT, "", DefaultCSVFormattorParser()
    ),
    COLUMN_NOTE: CSVColumn("noteText", COLUMN_NOTE, "", DefaultCSVFormattorParser()),
    COLUMN_TEMPERATURES: CSVColumn(
        "allTemperatures", COLUMN_TEMPERATURES, "", TemperaturCSVFormattorParser()
    ),
    COLUMN_SPOOL_VENDOR: CSVColumn(
        "vendor", COLUMN_SPOOL_VENDOR, "", FilamentCSVFormattorParser()
    ),
    COLUMN_SPOOL_NAME: CSVColumn(
        "spoolName", COLUMN_SPOOL_NAME, "", FilamentCSVFormattorParser()
    ),
    COLUMN_MATERIAL: CSVColumn(
        "material", COLUMN_MATERIAL, "", FilamentCSVFormattorParser()
    ),
    COLUMN_DIAMETER: CSVColumn(
        "diameter", COLUMN_DIAMETER, "", FilamentCSVFormattorParser()
    ),
    COLUMN_DENSITY: CSVColumn(
        "density", COLUMN_DENSITY, "", FilamentCSVFormattorParser()
    ),
    COLUMN_USED_LENGTH: CSVColumn(
        "usedLength", COLUMN_USED_LENGTH, "", FilamentCSVFormattorParser()
    ),
    COLUMN_CALCULATED_LENGTH: CSVColumn(
        "calculatedLength", COLUMN_CALCULATED_LENGTH, "", FilamentCSVFormattorParser()
    ),
    COLUMN_USED_WEIGHT: CSVColumn(
        "usedWeight", COLUMN_USED_WEIGHT, "", FilamentCSVFormattorParser()
    ),
    COLUMN_USED_FILAMENT_COSTS: CSVColumn(
        "usedCost", COLUMN_USED_FILAMENT_COSTS, "", FilamentCSVFormattorParser()
    ),
    COLUMN_ESTIMATED_FILAMENT_COSTS: CSVColumn(
        "filamentCost", COLUMN_ESTIMATED_FILAMENT_COSTS, "", CostsCSVFormattorParser()
    ),
    COLUMN_ESTIMATED_ELECTRICITY_COSTS: CSVColumn(
        "electricityCost",
        COLUMN_ESTIMATED_ELECTRICITY_COSTS,
        "",
        CostsCSVFormattorParser(),
    ),
    COLUMN_ESTIMATED_PRINTER_COSTS: CSVColumn(
        "printerCost", COLUMN_ESTIMATED_PRINTER_COSTS, "", CostsCSVFormattorParser()
    ),
    COLUMN_SPARE_PARTS_COSTS: CSVColumn(
        "sparePartsCost", COLUMN_SPARE_PARTS_COSTS, "", CostsCSVFormattorParser()
    ),
    COLUMN_OTHER_COSTS: CSVColumn(
        "otherCost", COLUMN_OTHER_COSTS, "", CostsCSVFormattorParser()
    ),
}


## OLD HEADER NAMES THE IMPORT STILL ACCEPTS
LEGACY_COLUMN_NAMES = {
    "Start Datetime [dd.mm.yyyy hh:mm]": COLUMN_START_DATETIME,
    "End Datetime [dd.mm.yyyy hh:mm]": COLUMN_END_DATETIME,
}


######################################################################### -> EXPORT TO CSV


def transform2CSV(allJobsDict):
    """Return the given print jobs as CSV text, header line first."""

    #  Write HEADER
    headerList = list()
    csvLine = ""
    for columnKey in ALL_COLUMNS_SORTED:
        csvColumn = ALL_COLUMNS[columnKey]
        label = '"' + csvColumn.columnLabel + '"'
        headerList.append(label)

    csvLine = ",".join(headerList) + "\n"
    # writer.writerow(headerList)
    # print(csvLine)
    yield csvLine

    # Write CSV-Content
    for job in allJobsDict:
        csvRow = list()
        for columnKey in ALL_COLUMNS_SORTED:
            # print(columnKey)
            csvColumn = ALL_COLUMNS[columnKey]
            csvColumnValue = '"' + csvColumn.getCSV(job) + '"'
            csvRow.append(csvColumnValue)
        csvLine = ",".join(csvRow) + "\n"
        # print(csvLine)
        yield csvLine
        # writer.writerow(csvRow)
    # result = si.getvalue()
    # return result


############################################################################ -> IMPORT CSV
mandatoryFieldNames = [
    ALL_COLUMNS[COLUMN_PRINT_RESULT].columnLabel,
    ALL_COLUMNS[COLUMN_FILE_NAME].columnLabel,
    ALL_COLUMNS[COLUMN_START_DATETIME].columnLabel,
    ALL_COLUMNS[COLUMN_DURATION].columnLabel,
]

# mandatoryFieldAvaiable = list()

columnOrderInFile = dict()


def parseCSV(
    csvFile4Import, updateParsingStatus, errorCollection, logger, deleteAfterParsing=True
):
    """Parse a CSV file into print job models.

    Args:
        csvFile4Import: Path of the CSV file.
        updateParsingStatus: Callback that reports the progress.
        errorCollection: List that collects parse errors.
        logger: Logger.
        deleteAfterParsing: Delete the file when done.
    """

    result = list()  # List with printJobModels
    lineNumber = 0
    try:
        with open(csvFile4Import) as csv_file:
            csv_reader = csv.reader(csv_file, delimiter=",")
            lineNumber = 0
            for row in csv_reader:
                lineNumber += 1

                # import time
                # time.sleep(1)
                updateParsingStatus(str(lineNumber))

                if lineNumber == 1:
                    # createColumnOrderFromHeader(row)
                    # mandatoryFieldCount = 0
                    mandatoryFieldAvaiable = list()
                    columnIndex = 0
                    for column in row:
                        column = column.strip()
                        column = LEGACY_COLUMN_NAMES.get(column, column)
                        if column in ALL_COLUMNS:
                            columnOrderInFile[columnIndex] = ALL_COLUMNS[column]
                            if column in mandatoryFieldNames:
                                mandatoryFieldAvaiable.append(column)
                                # mandatoryFieldCount += 1
                        columnIndex += 1
                    if len(mandatoryFieldAvaiable) != len(mandatoryFieldNames):
                        # if mandatoryFieldCount != len(mandatoryFieldNames):
                        # identify missing files
                        # mandatoryFieldMissing = mandatoryFieldNames -
                        #     mandatoryFieldAvaiable
                        mandatoryFieldMissing = list(
                            set(mandatoryFieldNames) - set(mandatoryFieldAvaiable)
                        )
                        errorCollection.append(
                            "Mandatory column is missing! '"
                            + "', '".join(mandatoryFieldMissing)
                            + "'"
                        )
                        break
                else:
                    # pre check, do we have values in the line?
                    isEmptyLine = True
                    for columnValue in row:
                        if StringUtils.isNotEmpty(columnValue):
                            isEmptyLine = False
                            break
                    if isEmptyLine == True:
                        # errorCollection.append("CSV Line: "+str(lineNumber)+" without
                        # values! <br/>") just skip this line
                        continue
                    printJobModel = PrintJobModel()
                    # parse line with header defined order
                    columnIndex = 0
                    for columnValue in row:
                        if columnIndex in columnOrderInFile:
                            csvColumn = columnOrderInFile[columnIndex]
                            if not csvColumn == None:
                                columnValue = columnValue.strip()
                                # check if mandatory value is missing
                                if len(columnValue) == 0:
                                    columnName = csvColumn.columnLabel
                                    if columnName in mandatoryFieldNames:
                                        errorCollection.append(
                                            "["
                                            + str(lineNumber)
                                            + "] Mandatory value for column '"
                                            + columnName
                                            + "' is missing!"
                                        )
                                        pass
                                else:
                                    csvColumn.parseAndAssignFieldValue(
                                        columnValue,
                                        printJobModel,
                                        errorCollection,
                                        lineNumber,
                                    )
                                pass
                        columnIndex += 1
                    if len(errorCollection) != 0:
                        logger.error(
                            "Reading error line '"
                            + str(lineNumber)
                            + "' in Column '"
                            + column
                            + "' "
                        )
                    else:
                        result.append(printJobModel)
            pass
    except Exception as e:
        errorMessage = (
            "CSV Parsing error. Line:'"
            + str(lineNumber)
            + "' Error:'"
            + str(e)
            + "' File:'"
            + csvFile4Import
            + "'"
        )
        errorCollection.append(errorMessage)
        logger.error(errorMessage)
    finally:
        if deleteAfterParsing:
            logger.info("Removing uploaded csv temp-file")
            try:
                os.remove(csvFile4Import)
            except Exception:
                pass
    return result
