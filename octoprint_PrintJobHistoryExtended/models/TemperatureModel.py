"""Database model of the temperatures of a print job."""

from peewee import (
    CharField,
    ForeignKeyField,
)

from octoprint_PrintJobHistoryExtended.models.BaseModel import BaseModel
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel


class TemperatureModel(BaseModel):
    """Print temperature of one sensor of a print job (the target held longest)."""

    printJob = ForeignKeyField(PrintJobModel, backref="temperatures", on_delete="CASCADE")

    sensorName = CharField(null=False)
    sensorValue = CharField(null=False)  # TODO needs to be refactored to float
