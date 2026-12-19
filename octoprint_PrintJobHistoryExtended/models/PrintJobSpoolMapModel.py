"""Database model linking print jobs to SpoolManager spools."""

from peewee import (
    ForeignKeyField,
    IntegerField,
)

from octoprint_PrintJobHistoryExtended.models.BaseModel import BaseModel
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel


class PrintJobSpoolMapModel(BaseModel):
    """Link of a print job to a SpoolManager spool it used."""

    printJob = ForeignKeyField(PrintJobModel, backref="spoolMap", on_delete="CASCADE")

    spoolManagerId = IntegerField()
