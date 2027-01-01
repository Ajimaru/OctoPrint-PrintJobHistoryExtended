"""Database model of a print job."""

from peewee import (
    CharField,
    DateTimeField,
    IntegerField,
    TextField,
)

from octoprint_PrintJobHistoryExtended.common import StringUtils
from octoprint_PrintJobHistoryExtended.models.BaseModel import BaseModel

# DO NOT IMPORT  from octoprint_PrintJobHistoryExtended.models.FilamentModel import
# FilamentModel


class PrintJobModel(BaseModel):
    """A print job: file, user, times, status, notes, snapshot and settings.

    Filament, costs and temperatures are separate models linked to it.
    """

    userName = CharField(null=True)
    fileOrigin = CharField(null=True)  # new since db-scheme2
    fileName = CharField(null=True)
    # TextField, because deep OctoPrint folder paths exceed the VARCHAR(255) a bare
    # CharField maps to on MySQL. SQLite ignores the length, MySQL truncates or rejects.
    filePathName = TextField(null=True)
    fileSize = IntegerField(null=True)
    printStartDateTime = DateTimeField(null=True)
    printEndDateTime = DateTimeField(null=True)
    duration = IntegerField(null=True)
    printStatusResult = CharField(null=True)
    # The note fields hold Quill HTML/Delta documents. As CharField they would map to
    # VARCHAR(255) on MySQL and silently lose content, so they are TextField.
    noteText = TextField(null=True)
    noteDeltaFormat = TextField(null=True)
    noteHtml = TextField(null=True)
    printedLayers = CharField(null=True)
    printedHeight = CharField(null=True)
    slicerSettingsAsText = TextField(null=True)
    technicalLog = TextField(null=True)  # since v8
    instanceName = CharField(
        null=True
    )  # since v9, identifies the OctoPrint instance in a shared database
    # since v11, JSON report of MaintenanceManagerProPlus for this print
    maintenanceReport = TextField(null=True)

    allTemperatures = None

    # {"bed": 90.0, "tool0": 215.0, ...}, per reported sensor the target held for most of
    # the print. Not a database field: the temperatures are stored through
    # TemperatureModel, this only carries the values from the tracking thread to the
    # capture.
    printTemperatures = None
    # Whether the delay before the first temperature reading is over.
    temperatureReadingStarted = False

    # What a printer-hosted file offered at the start of the print: the calculated
    # filament per tool, the preview image bytes and the slicer settings text. The printer
    # storage goes away with the connection, so a job that failed because of it is
    # captured from these. Not database fields either.
    calculatedFilamentAtStart = None
    previewImageAtStart = None
    slicerSettingsAtStart = None

    # Time the running job spent paused, and since when it is paused now (monotonic
    # clock). Not database fields: the capture takes them off the duration.
    pausedSeconds = 0.0
    pausedSince = None
    # The same as Klipper counts it, with the pauses at the printer itself, and how long
    # it had not printed when it was asked last.
    klipperPausedSeconds = 0.0
    klipperNotPrintingSeconds = None
    # Since when the running job is being canceled (monotonic clock).
    cancelingSince = None
    # Whether the printer did anything else than print since the job started.
    printerWasIdle = False
    # Whether the job started on an idle printer that has not printed since.
    waitsForPrinting = False

    # None until they are read. Read once, also if there are none: every further query is
    # one more chance to meet a broken connection.
    filamentModelsByToolId = None

    costModel = None
    areCostsLoaded = False
    # def initialize(self):
    # 	#  initialize with some a default
    # 	filamentModel = FilamentModel()
    # 	filamentModel.toolId
    # 	print("PrintJobModel.initialize")
    # 	pass

    # A job that was never saved cannot have child rows yet. Reading its backrefs would
    # still fire a query - one that runs outside any connection scope of the
    # DatabaseManager. During the capture that meant a dead pooled connection took the
    # whole print job down before it was ever stored.
    def _isPersisted(self):
        return self.get_id() != None

    def getCosts(self):
        """Return the cost model, loading it from the database if needed."""
        if (
            self.costModel == None
            and self.areCostsLoaded == False
            and self._isPersisted() == True
        ):
            # load costs from database
            self.costModel = self.costs.first()
            self.areCostsLoaded = True
        return self.costModel

    def setCosts(self, costModel):
        """Link a cost model to this print job."""
        costModel.printJob = self
        self.costModel = costModel

    def addFilamentModel(self, filamentModel):
        """Link a filament model to this print job, keyed by its tool id."""
        #  check preconditions
        if filamentModel == None:
            return
        if StringUtils.isEmpty(filamentModel.toolId):
            raise AttributeError("You can only add a FilamentModel with an toolId")

        filamentModel.printJob = self
        if self.filamentModelsByToolId == None:
            self._loadFilamentModels()

        self.filamentModelsByToolId[filamentModel.toolId] = filamentModel
        pass

    def getFilamentModels(self, withoutTotal=False):
        """Return the filament models; with ``withoutTotal`` without the total."""
        if self.filamentModelsByToolId == None:
            self._loadFilamentModels()
        allFilamentModels = self.filamentModelsByToolId.values()
        if withoutTotal:
            newAllFilamentModels = []
            for filamentModel in allFilamentModels:
                if filamentModel.toolId != "total":
                    newAllFilamentModels.append(filamentModel)
            allFilamentModels = newAllFilamentModels
            pass
        return allFilamentModels

    def getFilamentModelByToolId(self, toolId):
        """Return the filament model of a tool id, or None."""
        # load and init dict
        if self.filamentModelsByToolId == None:
            self._loadFilamentModels()

        if toolId in self.filamentModelsByToolId:
            return self.filamentModelsByToolId[toolId]
        return None

    def _loadFilamentModels(self):
        # Kept only once they are all read, as the temperatures are.
        filamentModels = {}
        if self._isPersisted() == True:
            for filament in self._getFilamentModelsFromAsso():
                filamentModels[filament.toolId] = filament
        self.filamentModelsByToolId = filamentModels

    def _getFilamentModelsFromAsso(self):
        return self.filaments  # fieldname from 'backref' in FilamentModel-Class

    # Because I don't know how to add relation-models to peewee I use a temp-array
    def addTemperatureModel(self, temperatureModel):
        """Link a temperature model to this print job."""
        if self.allTemperatures == None:
            self.allTemperatures = []
        temperatureModel.printJob = self
        self.allTemperatures.append(temperatureModel)
        pass

    def getTemperatureModels(self):
        """Return the temperature models, loaded once from the database."""
        # Memoised, because this used to append the database rows again on EVERY call:
        # reading the temperatures twice returned each of them twice. Priming the cache
        # before the connection is handed back (see DatabaseManager) calls this a second
        # time, which would have doubled every temperature in the dialog.
        if self.allTemperatures != None:
            return self.allTemperatures

        # Kept only once they are all read: the connection can break, and the next attempt
        # must not take an empty list for the answer.
        allTemperatures = []
        if self._isPersisted() == True:
            allTemperatures.extend(self._getTemperatureModelsFromAsso())
        self.allTemperatures = allTemperatures
        return self.allTemperatures

    def _getTemperatureModelsFromAsso(self):
        # all temperatures from asso
        allTemps = self.temperatures  # fieldname from 'backref' in TemperatureModel-Class
        return allTemps
