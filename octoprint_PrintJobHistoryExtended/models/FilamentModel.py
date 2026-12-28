# from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel

"""Database model of the filament use of a print job."""

from peewee import (
    CharField,
    FloatField,
    ForeignKeyField,
)

from octoprint_PrintJobHistoryExtended.models.BaseModel import BaseModel
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel


class FilamentModel(BaseModel):
    """Filament used by one tool of a print job, or the total (tool id ``total``)."""

    printJob = ForeignKeyField(PrintJobModel, backref="filaments", on_delete="CASCADE")

    vendor = CharField(null=True)
    diameter = FloatField(null=True)
    density = FloatField(null=True)
    material = CharField(null=True)
    spoolName = CharField(null=True)  # datetime 2 char
    spoolCost = FloatField(
        null=True
    )  # Char -> FloatField #datetime 2 char not visible, just for the archive
    # spoolCostUnit = CharField(null=True) removed in version 7
    # Filament on the full spool in grams (totalWeight of SpoolManagerExtended). With
    # spoolCost it gives the price per gram, which the used weight is multiplied with.
    weight = FloatField(null=True)
    usedLength = FloatField(null=True)
    calculatedLength = FloatField(null=True)
    usedWeight = FloatField(null=True)
    usedCost = FloatField(null=True)
    toolId = CharField(null=True)  # since V4
