"""Database model of the temperatures of a print job."""

import math

from peewee import (
    CharField,
    FloatField,
    ForeignKeyField,
)

from octoprint_PrintJobHistoryExtended.common import StringUtils
from octoprint_PrintJobHistoryExtended.models.BaseModel import BaseModel
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel


class TemperatureField(FloatField):
    """A temperature in °C; None for everything that is no number.

    A print job must not be lost because of its temperature, and an external database
    holds texts such as "-" until its scheme is upgraded to version 13.
    """

    def adapt(self, value):
        """Return the value as float, or None if it is no finite number."""
        temperature = StringUtils.transformToFloatOrNone(value)
        if temperature is None or not math.isfinite(temperature):
            return None
        return temperature


class TemperatureModel(BaseModel):
    """Print temperature of one sensor of a print job (the target held longest)."""

    printJob = ForeignKeyField(PrintJobModel, backref="temperatures", on_delete="CASCADE")

    sensorName = CharField(null=False)
    # Text up to V12. None if the printer reported no temperature.
    sensorValue = TemperatureField(null=True)
