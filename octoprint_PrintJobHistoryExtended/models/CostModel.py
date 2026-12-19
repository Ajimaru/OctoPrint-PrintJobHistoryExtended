# from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel

"""Database model of the costs of a print job."""

from peewee import (
    BooleanField,
    CharField,
    FloatField,
    ForeignKeyField,
    TextField,
)

from octoprint_PrintJobHistoryExtended.models.BaseModel import BaseModel
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel


# Since V7
class CostModel(BaseModel):
    """Costs of a print job: filament, electricity, printer wear and other costs."""

    printJob = ForeignKeyField(
        PrintJobModel, backref="costs", on_delete="CASCADE", null=True, unique=True
    )

    # maybe later add costs-settings, like Purchase price, Maintenance costs...

    #             var costData = {
    #                 filename: filename,
    #                 filepath: filepath,
    #                 filamentCost: filamentCost,
    #                 electricityCost: electricityCost,
    #                 printerCost: printerCost,
    #                 otherCostLabel: otherCostLabel,
    #                 otherCost: otherCost,
    #             }

    totalCosts = FloatField(null=True)
    filamentCost = FloatField(null=True)
    electricityCost = FloatField(null=True)
    printerCost = FloatField(null=True)
    otherCostLabel = TextField(null=True)
    otherCost = FloatField(null=True)
    withDefaultSpoolValues = BooleanField(null=True)

    # Since V10 Energy measured for this job, and where the electricity figure came from
    # ("tasmota" or "none"). Kept alongside the cost so a later change of the kWh price
    # stays traceable.
    electricityKwh = FloatField(null=True)
    costSource = CharField(null=True)

    # Since V12 Spare parts worn by this job, as MaintenanceManagerProPlus reports them
    # (or typed in).
    sparePartsCost = FloatField(null=True)


# The parts that make up totalCosts.
COST_PARTS = (
    "filamentCost",
    "electricityCost",
    "printerCost",
    "sparePartsCost",
    "otherCost",
)


def costParts(costModel):
    """The stored values of the cost parts, None where a part is empty."""
    return [getattr(costModel, name) for name in COST_PARTS]


def sumOfCostParts(costModel):
    """totalCosts as the sum of the cost parts; empty or unreadable parts count as
    zero."""
    total = 0.0
    for value in costParts(costModel):
        try:
            total += float(value) if value is not None else 0.0
        except (TypeError, ValueError):
            pass
    return total
