from peewee import (
    CharField,
    ForeignKeyField,
)

from octoprint_PrintJobHistoryExtended.models.BaseModel import BaseModel
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel


class TemperatureModel(BaseModel):
    printJob = ForeignKeyField(PrintJobModel, backref="temperatures", on_delete="CASCADE")

    sensorName = CharField(null=False)
    sensorValue = CharField(null=False)  # TODO needs to be refactored to float
