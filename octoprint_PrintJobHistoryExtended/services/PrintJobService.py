# from octoprint_PrintJobHistoryExtended import PrintJobModel

"""Create, save and load print jobs."""

from octoprint_PrintJobHistoryExtended.models.FilamentModel import FilamentModel
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel


class PrintJobService:
    """Create, save and load print jobs through the database manager."""

    def __init__(self, databaseManager):
        self.databaseManager = databaseManager
        pass

    def createWithDefaults(self):
        """Return a new print job with an empty total filament model."""
        newPrintJobModel = PrintJobModel()
        totalFilament = FilamentModel()
        totalFilament.toolId = "total"
        newPrintJobModel.addFilamentModel(totalFilament)
        return newPrintJobModel

    def savePrintJob(self, printJobModel):
        """Insert a new print job or update an existing one."""
        if printJobModel.databaseId == None:
            return self.databaseManager.insertPrintJob(printJobModel)
        else:
            return self.databaseManager.updatePrintJob(printJobModel)

    def loadPrintJob(self, databaseId):
        """Return a print job by id, or None."""
        if databaseId == None:
            return None
        printJobModel = self.databaseManager.loadPrintJob(databaseId)
        return printJobModel
