from peewee import (
    ForeignKeyField,
    IntegerField,
)

from octoprint_PrintJobHistoryExtended.models.BaseModel import BaseModel
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel


class PrintJobSpoolMapModel(BaseModel):
    printJob = ForeignKeyField(PrintJobModel, backref="spoolMap", on_delete="CASCADE")

    spoolManagerId = IntegerField()
