"""Database access of the plugin: local SQLite or external MySQL."""

import copy
import datetime
import logging
import os
import pathlib
import re
import shutil
import sqlite3
import tempfile
import threading
import time
from contextlib import closing, contextmanager

# Explicit imports instead of "from peewee import *": the star-import is what silently
# made PostgresqlDatabase available, and an explicit list makes the supported backends
# visible.
from peewee import (
    DatabaseError,
    DateField,
    DateTimeField,
    DecimalField,
    FloatField,
    IntegerField,
    InterfaceError,
    MySQLDatabase,
    OperationalError,
    SchemaManager,
    SqliteDatabase,
    chunked,
    fn,
)
from playhouse.pool import PooledMySQLDatabase
from playhouse.shortcuts import model_to_dict

from octoprint_PrintJobHistoryExtended.api import TransformPrintJob2JSON
from octoprint_PrintJobHistoryExtended.common import (
    FileNames,
    PrintCalendar,
    SQLDump,
    StringUtils,
)
from octoprint_PrintJobHistoryExtended.common.ErrorMessages import (
    classifyConnectionError,
)
from octoprint_PrintJobHistoryExtended.common.ImportRefusedError import (
    ImportRefusedError,
)
from octoprint_PrintJobHistoryExtended.common.PrintJobUtils import fileOriginOrLocal
from octoprint_PrintJobHistoryExtended.common.SettingsKeys import SettingsKeys
from octoprint_PrintJobHistoryExtended.common.StringUtils import N_
from octoprint_PrintJobHistoryExtended.models.CostModel import CostModel
from octoprint_PrintJobHistoryExtended.models.FilamentModel import FilamentModel
from octoprint_PrintJobHistoryExtended.models.PluginMetaDataModel import (
    PluginMetaDataModel,
)
from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel

# from octoprint_PrintJobHistoryExtended.models.PrintJobSpoolMapModel import
#     PrintJobSpoolMapModel
from octoprint_PrintJobHistoryExtended.models.TemperatureModel import TemperatureModel
from octoprint_PrintJobHistoryExtended.WrappedLoggingHandler import WrappedLoggingHandler

FORCE_CREATE_TABLES = False
SQL_LOGGING = False

CURRENT_DATABASE_SCHEME_VERSION = 13

# Scheme versions below this one can only be migrated on a local SQLite database, because
# the migration scripts for 1..8 are raw sqlite3 scripts (PRAGMA, single-quoted
# identifiers, the SQLite table-rebuild idiom). External databases start at this version.
FIRST_PORTABLE_SCHEME_VERSION = 8

# MySQL error codes / messages that mean "the connection is gone, reconnecting will fix
# it" Loading this many jobs into memory at once is legitimate for the export and report
# paths, but worth a line in the log - it is the first thing to look at if the server
# starts running out of memory.
MATERIALIZE_WARNING_THRESHOLD = 20000

# Slots in the MySQL connection pool, and how long a thread waits for a free one before
# giving up. Queries are short, so a burst of parallel requests queues briefly instead of
# failing; the timeout only exists so a genuinely stuck connection cannot hang a request
# for ever.
POOL_MAX_CONNECTIONS = 16
POOL_WAIT_TIMEOUT_IN_SECONDS = 10

# Seconds to wait for the server while OctoPrint runs. Without them one that hangs, not
# even refusing the connection, would hold up all events of OctoPrint for ever. Longer
# than below: a print job must not be lost because the disk of the server is busy.
SERVER_CONNECT_TIMEOUT = 5
SERVER_READ_TIMEOUT = 30
SERVER_WRITE_TIMEOUT = 30

# Seconds to wait for a database that is only looked at, e.g. by the connection test.
LOOK_CONNECT_TIMEOUT = 5
LOOK_READ_TIMEOUT = 15

# Seconds a copy of a SQLite database waits for others to finish writing it.
COPY_TIMEOUT = 30
SQLITE_DONE = 101

# Print jobs named in one DELETE, so a long history does not exceed what fits into one.
DELETE_BATCH_SIZE = 100

# Rows in one INSERT of an import. Old SQLite versions take 999 values at most.
IMPORT_BATCH_SIZE = 50

LOST_CONNECTION_ERROR_CODES = (2006, 2013, 2055)
LOST_CONNECTION_MESSAGES = ("server has gone away", "lost connection", "broken pipe")
# What PyMySQL raises for everything on a connection that broke before, e.g. the rollback
# of the transaction. The error that tells why is buried by it.
DEAD_CONNECTION_ERROR_CODE = 0
CANNOT_CONNECT_ERROR_CODE = 2003
# Between two attempts to reach a server that is gone, e.g. because it restarts.
RECONNECT_PAUSE_SECONDS = 2

# The server rolled a whole transaction back in favour of another one and expects it to be
# run again. 1213 is a deadlock. 1020 comes from MariaDB, by default as of 11.6.2: another
# transaction changed a row after this one had read it.
TRANSACTION_CONFLICT_ERROR_CODES = (1213, 1020)
TRANSACTION_ATTEMPTS = 5
# Before the second attempt, more before each further one. Without it, two instances that
# write a lot stay in step and meet again and again.
TRANSACTION_PAUSE_SECONDS = 0.1

SAFE_SQL_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9_]+$")

# List all Models
MODELS = [PluginMetaDataModel, PrintJobModel, FilamentModel, TemperatureModel, CostModel]


class _PrintJobGoneError(Exception):
    """The print job to change is not in the database anymore."""


class _OutcomeUnknownError(Exception):
    """The connection broke while the server committed, and it did not come back: a print
    job is stored or not."""


def filamentsForStatistic(filaments):
    """Filament entries of one job to count in the statistic.

    Recorded jobs carry one entry per tool plus their "total"; counting both would count
    everything twice. Imported jobs carry only the "total", which is then used.
    """
    perTool = [filla for filla in filaments if filla.toolId != "total"]
    return perTool or [filla for filla in filaments if filla.toolId == "total"]


class DatabaseManager:
    """Open the database, upgrade its schema and run all print job queries."""

    class DatabaseSettings:
        """Carrier for everything needed to open a database connection.

        Deliberately a plain object and not the plugin settings themselves, because the
        connection test and the meta-data reader build a connection from a candidate
        configuration, and the local -> external copy swaps one in and restores it
        afterwards.
        """

        def __init__(self):
            self.baseFolder = ""
            self.fileLocation = ""
            self.useExternal = False
            self.type = "sqlite"
            self.name = ""
            self.host = ""
            self.port = 3306
            self.user = ""
            self.password = ""

        def __str__(self):
            # The password is masked on purpose: this object is logged to octoprint.log.
            return (
                "DatabaseSettings[useExternal="
                + str(self.useExternal)
                + ", type="
                + str(self.type)
                + ", host="
                + str(self.host)
                + ", port="
                + str(self.port)
                + ", name="
                + str(self.name)
                + ", user="
                + str(self.user)
                + ", password="
                + ("***" if self.password else "")
                + ", fileLocation="
                + str(self.fileLocation)
                + "]"
            )

        def signature(self):
            """What tells one connection from another.

            Unlike str() it holds the password, so never log it.
            """
            if self.useExternal == False:
                return ("sqlite", self.fileLocation)
            return (
                self.type,
                self.host,
                self.port,
                self.name,
                self.user,
                self.password,
            )

    def __init__(self, parentLogger, sqlLoggingEnabled):

        self.sqlLoggingEnabled = sqlLoggingEnabled
        self._logger = logging.getLogger(
            parentLogger.name + "." + self.__class__.__name__
        )
        self._sqlLogger = logging.getLogger(
            parentLogger.name + "." + self.__class__.__name__ + ".SQL"
        )

        self._database = None
        # Replaced whenever the database is closed or connected, see _executeWithRetry().
        self._databaseToken = object()
        self._databaseFileLocation = None
        self._sendDataToClient = None
        self._databaseSettings = DatabaseManager.DatabaseSettings()
        self._instanceName = ""
        # True when an external database needs a migration that we refuse to run
        # automatically
        self._schemeUpgradeNeeded = False
        # Guards copyPrintJobDataToExternalDatabase against running twice at the same
        # time.
        self._copyDatabaseLock = threading.Lock()
        # Serialises rebuilds of self._database, so two threads cannot swap the object
        # (and close the outgoing pool) at the same time.
        self._connectionRebuildLock = threading.RLock()
        # Per-thread nesting depth of _connectionScope. peewee keeps its connection state
        # in threading.local, so the depth has to be per-thread as well.
        self._connectionDepth = threading.local()

    #################################################################### private functions

    def _isMissingTableError(self, errorMessage):
        """Does this error mean "the table is not there yet"? The wording differs per
        backend."""
        return (
            errorMessage.startswith("no such table")  # SQLite
            or "doesn't exist" in errorMessage
        )  # MySQL, error 1146

    def _createOrUpgradeSchemeIfNecessary(self):
        schemeVersionFromDatabaseModel = None
        try:
            schemeVersionFromDatabaseModel = PluginMetaDataModel.get(
                PluginMetaDataModel.key == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
            )
            pass
        except Exception as e:
            errorMessage = str(e)
            if self._isMissingTableError(errorMessage):
                self._logger.info("Create database-table, because didn't exists")
                self._createDatabaseTables()
            else:
                self._logger.error(str(e))

        if not schemeVersionFromDatabaseModel == None:
            currentDatabaseSchemeVersion = int(schemeVersionFromDatabaseModel.value)
            if currentDatabaseSchemeVersion < CURRENT_DATABASE_SCHEME_VERSION:
                # An external database can be shared by several OctoPrint instances.
                # Letting each of them start an ALTER TABLE on it at boot is a corruption
                # path, so the migration is deferred to an explicit button in the
                # settings.
                if self._databaseSettings.useExternal == True:
                    self._logger.warning(
                        "Database-scheme upgrade needed, but it is not done "
                        "automatically for an "
                        "external database. Use the 'Upgrade database scheme' button in "
                        "the plugin "
                        "settings (Storage tab)."
                    )
                    self._schemeUpgradeNeeded = True
                    return

                # evautate upgrade steps (from 1-2 , 1...6)
                self._logger.info(
                    "We need to upgrade the database scheme from: '"
                    + str(currentDatabaseSchemeVersion)
                    + "' to: '"
                    + str(CURRENT_DATABASE_SCHEME_VERSION)
                    + "'"
                )

                try:
                    self.backupDatabaseFile(self._databasePath)
                    self._upgradeDatabase(
                        currentDatabaseSchemeVersion, CURRENT_DATABASE_SCHEME_VERSION
                    )
                except Exception as e:
                    self._logger.error("Error during database upgrade!!!!")
                    self._logger.exception(e)
                    return
                self._logger.info("Database-scheme successfully upgraded.")
                self._schemeUpgradeNeeded = False
            else:
                self._schemeUpgradeNeeded = False
        pass

    def upgradeDatabaseScheme(self):
        """Run the pending migration explicitly. Used for external databases, where the
        automatic upgrade at startup is refused on purpose."""
        result = {"success": False, "errorMessage": None, "schemeVersion": None}
        try:
            schemeVersionModel = PluginMetaDataModel.get(
                PluginMetaDataModel.key == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
            )
            currentDatabaseSchemeVersion = int(schemeVersionModel.value)

            if currentDatabaseSchemeVersion >= CURRENT_DATABASE_SCHEME_VERSION:
                result["success"] = True
                result["schemeVersion"] = currentDatabaseSchemeVersion
                return result

            if self._databaseSettings.useExternal == True:
                # Not over the connection in use: that one gives up on a statement that
                # takes long, and the server might go on with it.
                database = self._buildDatabaseConnection(pooled=False)
                with database.connection_context():
                    self._migrate(
                        database, self._databaseSettings, currentDatabaseSchemeVersion
                    )
            else:
                self._upgradeDatabase(
                    currentDatabaseSchemeVersion, CURRENT_DATABASE_SCHEME_VERSION
                )

            schemeVersionModel = PluginMetaDataModel.get(
                PluginMetaDataModel.key == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
            )
            result["schemeVersion"] = int(schemeVersionModel.value)
            result["success"] = True
            self._schemeUpgradeNeeded = False
        except Exception as e:
            result["errorMessage"] = (
                "An internal error occurred while upgrading the database scheme."
            )
            self._logger.error("Error during manual database upgrade")
            self._logger.exception(e)
        return result

    # Creates a .db copy of the local SQLite database WITHOUT migrating it, so the
    # frontend can download the backup BEFORE the scheme upgrade runs.
    def createLocalDatabaseBackup(self):
        """Back up the local SQLite database file.

        Returns:
            A dict with ``success``, ``backupFileName`` and ``errorMessage``.
        """
        result = {"success": False, "backupFileName": None, "errorMessage": None}
        if self._databaseSettings.useExternal == True:
            result["errorMessage"] = (
                "A database file backup is only available for the local SQLite database."
            )
            return result
        try:
            backupFilePath = self.backupDatabaseFile(
                os.path.dirname(self._databaseFileLocation)
            )
            if backupFilePath == None:
                result["errorMessage"] = (
                    "Could not create the database file backup (no database file found)."
                )
                return result
            result["backupFileName"] = os.path.basename(backupFilePath)
            result["success"] = True
        except Exception:
            self._logger.exception("createLocalDatabaseBackup")
            result["errorMessage"] = "Could not create the database file backup."
        return result

    # Plain-SQL dump of the external MySQL database, so no mysqldump binary is required on
    # the host.
    def exportMySQLDatabaseDump(self):
        """Return a dump of the external MySQL database, if one is in use."""
        if (
            self._databaseSettings.useExternal == False
            or self._databaseSettings.type != SettingsKeys.KEY_DATABASE_TYPE_MYSQL
        ):
            return {
                "success": False,
                "dump": None,
                "errorMessage": "Database dump export is only supported for external "
                "MySQL databases.",
            }
        try:
            # Rebuilding the live connection would cut off the threads working with it.
            database = self._buildDatabaseConnection(pooled=False)
            # One snapshot for all tables, as jobs may be stored meanwhile.
            with database.connection_context(), database.atomic("REPEATABLE READ"):
                dump = self._generateMySQLDumpText(database)
            return {"success": True, "dump": dump, "errorMessage": None}
        except Exception:
            self._logger.exception("exportMySQLDatabaseDump")
            return {
                "success": False,
                "dump": None,
                "errorMessage": "Could not export the database dump.",
            }

    def _generateMySQLDumpText(self, database):
        # raw connection, needed for proper SQL value escaping
        rawConnection = database.connection()

        schemeVersion = str(CURRENT_DATABASE_SCHEME_VERSION)
        try:
            schemeVersion = str(
                PluginMetaDataModel.select()
                .where(
                    PluginMetaDataModel.key
                    == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
                )
                .get(database)
                .value
            )
        except Exception:
            self._logger.warning(
                "Could not read the database scheme version for the dump header, using "
                "default."
            )

        now = datetime.datetime.now()
        dumpLines = [
            SQLDump.MARKER,
            SQLDump.SCHEME_VERSION + schemeVersion,
            "-- database: " + str(self._databaseSettings.name),
            "-- exportDate: " + now.strftime("%Y-%m-%d %H:%M:%S"),
            "",
            *SQLDump.OPENING,
            "",
        ]

        for model in MODELS:
            tableName = self._assertSafeSQLIdentifier(model._meta.table_name)

            dumpLines.append("DROP TABLE IF EXISTS `" + tableName + "`;")

            cursor = database.execute_sql("SHOW CREATE TABLE `" + tableName + "`")
            dumpLines.append(cursor.fetchone()[1] + ";")
            dumpLines.append("")

            cursor = database.execute_sql("SHOW COLUMNS FROM `" + tableName + "`")
            columnNames = [
                self._assertSafeSQLIdentifier(column[0]) for column in cursor.fetchall()
            ]
            columnList = ", ".join(["`" + columnName + "`" for columnName in columnNames])

            cursor = database.execute_sql(
                "SELECT " + columnList + " FROM `" + tableName + "`"
            )
            for row in cursor.fetchall():
                valueList = ", ".join([rawConnection.escape(value) for value in row])
                dumpLines.append(
                    "INSERT INTO `"
                    + tableName
                    + "` ("
                    + columnList
                    + ") VALUES ("
                    + valueList
                    + ");"
                )
            dumpLines.append("")

        dumpLines.append(SQLDump.CLOSING)
        return "\n".join(dumpLines)

    def _migrate(self, database, databaseSettings, schemeVersion):
        """Upgrade the scheme of a database that is not the one in use, or over another
        connection.

        Args:
            database: Connection to the database.
            databaseSettings: Settings that describe it.
            schemeVersion: Its scheme version.
        """
        # The migrations work on the database of their manager.
        manager = DatabaseManager(self._logger, False)
        manager._databaseSettings = databaseSettings
        manager._databaseFileLocation = databaseSettings.fileLocation
        manager._instanceName = self._instanceName
        manager._database = database
        manager._upgradeDatabase(schemeVersion, CURRENT_DATABASE_SCHEME_VERSION)

    def _upgradeDatabase(self, currentDatabaseSchemeVersion, targetDatabaseSchemeVersion):

        migrationFunctions = [
            self._upgradeFrom1To2,
            self._upgradeFrom2To3,
            self._upgradeFrom3To4,
            self._upgradeFrom4To5,
            self._upgradeFrom5To6,
            self._upgradeFrom6To7,
            self._upgradeFrom7To8,
            self._upgradeFrom8To9,
            self._upgradeFrom9To10,
            self._upgradeFrom10To11,
            self._upgradeFrom11To12,
            self._upgradeFrom12To13,
        ]

        # Migrations 1..8 are raw sqlite3 scripts (PRAGMA, single-quoted identifiers, the
        # SQLite table-rebuild idiom) and cannot run against MySQL.
        if (
            self._databaseSettings.useExternal == True
            and currentDatabaseSchemeVersion < FIRST_PORTABLE_SCHEME_VERSION
        ):
            raise DatabaseError(
                "Upgrades from scheme version "
                + str(currentDatabaseSchemeVersion)
                + " are not supported for external databases. Migrate the local database "
                "first, "
                "then copy it to the external database."
            )

        for migrationMethodIndex in range(
            currentDatabaseSchemeVersion - 1, targetDatabaseSchemeVersion - 1
        ):
            self._logger.info(
                "Database migration from '"
                + str(migrationMethodIndex + 1)
                + "' to '"
                + str(migrationMethodIndex + 2)
                + "'"
            )
            migrationFunctions[migrationMethodIndex]()
            pass
        pass

    def _upgradeFrom12To13(self):
        self._logger.info(" Starting 12 -> 13")
        # What is changed:
        # - TemperatureModel:
        # 	- sensorValue: text -> number, and empty instead of "-" without a temperature
        tableName = self._assertSafeSQLIdentifier("pjh_temperaturemodel")
        columnTypes = {
            column.name: column.data_type.upper()
            for column in self._database.get_columns(tableName)
        }

        # All or nothing in SQLite. MySQL commits with every ALTER TABLE, so each step can
        # be repeated there.
        with self._database.atomic():
            # Checked first so a half-applied migration still completes.
            if "CHAR" not in columnTypes["sensorValue"]:
                self._logger.info("  column 'sensorValue' already is a number, skipping")
            elif isinstance(self._database, SqliteDatabase):
                self._temperaturesToNumbersInSQLite(tableName)
            else:
                self._temperaturesToNumbersInMySQL(tableName)

            PluginMetaDataModel.update(value="13").where(
                PluginMetaDataModel.key == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
            ).execute(self._database)

        self._logger.info(" Successfully 12 -> 13")

    def _readTemperatureTexts(self, tableName):
        """Each text in the temperature column once, with the number it stands for."""
        cursor = self._database.execute_sql(
            "SELECT sensorValue, COUNT(*) FROM " + tableName + " GROUP BY sensorValue"
        )
        temperatures = []
        for text, rowCount in cursor.fetchall():
            temperature = TemperatureModel.sensorValue.python_value(text)
            if temperature is None and (text or "").strip() not in ("", "-"):
                self._logger.warning(
                    "  '%s' is no temperature, left empty in %s rows", text, rowCount
                )
            temperatures.append((text, temperature))
        return temperatures

    # SQLite cannot change the type of a column. The SQL is spelled out, as the model may
    # change again.
    def _temperaturesToNumbersInSQLite(self, tableName):
        oldTableName = tableName + "_old"
        self._database.execute_sql(
            "ALTER TABLE " + tableName + " RENAME TO " + oldTableName
        )
        self._database.execute_sql(
            'CREATE TABLE "' + tableName + '" ('
            '"databaseId" INTEGER NOT NULL PRIMARY KEY, '
            '"created" DATETIME NOT NULL, '
            '"printJob_id" INTEGER NOT NULL, '
            '"sensorName" VARCHAR(255) NOT NULL, '
            '"sensorValue" REAL, '
            'FOREIGN KEY ("printJob_id") REFERENCES "pjh_printjobmodel" ("databaseId") '
            "ON DELETE CASCADE)"
        )
        for text, temperature in self._readTemperatureTexts(oldTableName):
            self._database.execute_sql(
                "INSERT INTO " + tableName + " "
                "(databaseId, created, printJob_id, sensorName, sensorValue) "
                "SELECT databaseId, created, printJob_id, sensorName, ? FROM "
                + oldTableName
                + " WHERE sensorValue IS ?",
                (temperature, text),
            )
        # Its index goes with it, so the name is free again.
        self._database.execute_sql("DROP TABLE " + oldTableName)
        self._database.execute_sql(
            'CREATE INDEX "temperaturemodel_printJob_id" ON "'
            + tableName
            + '" ("printJob_id")'
        )

    def _temperaturesToNumbersInMySQL(self, tableName):
        modifyColumn = "ALTER TABLE " + tableName + " MODIFY COLUMN sensorValue "
        self._database.execute_sql(modifyColumn + "VARCHAR(255) NULL")
        for text, temperature in self._readTemperatureTexts(tableName):
            if text is None:
                continue
            self._database.execute_sql(
                "UPDATE " + tableName + " SET sensorValue = %s WHERE sensorValue = %s",
                (None if temperature is None else str(temperature), text),
            )
        self._database.execute_sql(modifyColumn + "DOUBLE NULL")

    def _upgradeFrom11To12(self):
        self._logger.info(" Starting 11 -> 12")
        # What is changed:
        # - CostModel:
        # 	- Add Column: sparePartsCost
        #
        # MaintenanceManagerProPlus reports what the spare parts a print wore cost.
        tableName = self._assertSafeSQLIdentifier("pjh_costmodel")
        columnNames = [column.name for column in self._database.get_columns(tableName)]
        floatColumnType = (
            "DOUBLE" if self._databaseSettings.useExternal == True else "REAL"
        )

        # Checked first so a half-applied migration still completes.
        if "sparePartsCost" in columnNames:
            self._logger.info(
                "  column 'sparePartsCost' already present, skipping ALTER TABLE"
            )
        else:
            self._database.execute_sql(
                "ALTER TABLE "
                + tableName
                + " ADD COLUMN sparePartsCost "
                + floatColumnType
            )

        PluginMetaDataModel.update(value="12").where(
            PluginMetaDataModel.key == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
        ).execute(self._database)

        self._logger.info(" Successfully 11 -> 12")
        pass

    def _upgradeFrom10To11(self):
        self._logger.info(" Starting 10 -> 11")
        # What is changed:
        # - PrintJobModel:
        # 	- Add Column: maintenanceReport
        #
        # MaintenanceManagerProPlus reports what a print wore; the job keeps it as JSON.
        tableName = self._assertSafeSQLIdentifier("pjh_printjobmodel")
        columnNames = [column.name for column in self._database.get_columns(tableName)]

        # Checked first so a half-applied migration still completes.
        if "maintenanceReport" in columnNames:
            self._logger.info(
                "  column 'maintenanceReport' already present, skipping ALTER TABLE"
            )
        else:
            self._database.execute_sql(
                "ALTER TABLE " + tableName + " ADD COLUMN maintenanceReport TEXT"
            )

        PluginMetaDataModel.update(value="11").where(
            PluginMetaDataModel.key == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
        ).execute(self._database)

        self._logger.info(" Successfully 10 -> 11")
        pass

    def _upgradeFrom9To10(self):
        self._logger.info(" Starting 9 -> 10")
        # What is changed:
        # - CostModel:
        # 	- Add Column: electricityKwh
        # 	- Add Column: costSource
        #
        # Electricity cost is now measured through the Tasmota plugin rather than
        # estimated from a static wattage, so the job records how many kWh it was based on
        # and where the figure came from.
        tableName = self._assertSafeSQLIdentifier("pjh_costmodel")
        columnNames = [column.name for column in self._database.get_columns(tableName)]

        # SQLite spells a float REAL, MySQL treats REAL as an alias whose precision
        # depends on REAL_AS_FLOAT, so name DOUBLE explicitly there.
        floatColumnType = (
            "DOUBLE" if self._databaseSettings.useExternal == True else "REAL"
        )

        # Each column is checked on its own so a half-applied migration still completes.
        if "electricityKwh" in columnNames:
            self._logger.info(
                "  column 'electricityKwh' already present, skipping ALTER TABLE"
            )
        else:
            self._database.execute_sql(
                "ALTER TABLE "
                + tableName
                + " ADD COLUMN electricityKwh "
                + floatColumnType
            )

        if "costSource" in columnNames:
            self._logger.info(
                "  column 'costSource' already present, skipping ALTER TABLE"
            )
        else:
            self._database.execute_sql(
                "ALTER TABLE " + tableName + " ADD COLUMN costSource VARCHAR(255)"
            )

        PluginMetaDataModel.update(value="10").where(
            PluginMetaDataModel.key == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
        ).execute(self._database)

        self._logger.info(" Successfully 9 -> 10")
        pass

    def _upgradeFrom8To9(self):
        self._logger.info(" Starting 8 -> 9")
        # What is changed:
        # - PrintJobModel:
        # 	- Add Column: instanceName
        #
        # First migration that runs through peewee instead of a raw sqlite3 script, so it
        # works on SQLite and MySQL alike. The column check makes it idempotent, which
        # matters because several OctoPrint instances may point at the same external
        # database and each of them will reach this code.
        tableName = self._assertSafeSQLIdentifier("pjh_printjobmodel")
        columnNames = [column.name for column in self._database.get_columns(tableName)]
        if "instanceName" in columnNames:
            self._logger.info(
                "  column 'instanceName' already present, skipping ALTER TABLE"
            )
        else:
            self._database.execute_sql(
                "ALTER TABLE " + tableName + " ADD COLUMN instanceName VARCHAR(255)"
            )

        # Rows that existed before this migration came from this instance's own local
        # database, so they can be attributed. On an external database a NULL may belong
        # to any instance, so it is left alone.
        if (
            self._databaseSettings.useExternal == False
            and StringUtils.isEmpty(self._instanceName) == False
        ):
            updatedRows = (
                PrintJobModel.update(instanceName=self._instanceName)
                .where(PrintJobModel.instanceName.is_null())
                .execute(self._database)
            )
            self._logger.info(
                "  assigned instance name '"
                + self._instanceName
                + "' to "
                + str(updatedRows)
                + " existing print jobs"
            )

        PluginMetaDataModel.update(value="9").where(
            PluginMetaDataModel.key == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
        ).execute(self._database)

        self._logger.info(" Successfully 8 -> 9")
        pass

    def _upgradeFrom7To8(self):
        self._logger.info(" Starting 7 -> 8")
        # What is changed:
        # - PrintJobModel:
        # 	- Add Column: technicalLog

        connection = sqlite3.connect(self._databaseFileLocation)
        cursor = connection.cursor()

        sql = """
        PRAGMA foreign_keys=off;
        BEGIN TRANSACTION;

            ALTER TABLE 'pjh_printjobmodel' ADD 'technicalLog' TEXT;

                UPDATE 'pjh_pluginmetadatamodel' SET value=8 WHERE
                    key='databaseSchemeVersion';
        COMMIT;
        PRAGMA foreign_keys=on;
        """
        cursor.executescript(sql)

        connection.close()

        self._logger.info(" Successfully 7 -> 8")
        pass

    def _upgradeFrom6To7(self):
        self._logger.info(" Starting 6 -> 7")

        connection = sqlite3.connect(self._databaseFileLocation)
        cursor = connection.cursor()

        ## Changeset
        # - NEW CostModel
        # - Dropping costUnit, because now there is a general plugin-setting

        # 			ALTER TABLE "pjh_filamentmodel" DROP COLUMN "spoolCostUnit"; Not
        # 			    working for DB Release < 3.30.0 (official 3.35.0)
        sql = """
        PRAGMA foreign_keys=off;
        BEGIN TRANSACTION;

            CREATE TABLE "pjh_costmodel" ("databaseId" INTEGER NOT NULL PRIMARY KEY,
            "created" DATETIME NOT NULL,
            "printJob_id" INTEGER NOT NULL,
            "totalCosts" REAL,
            "filamentCost" REAL,
            "electricityCost" REAL,
            "printerCost" REAL,
            "otherCostLabel" VARCHAR(255),
            "otherCost" REAL,
            "withDefaultSpoolValues" INTEGER,
            FOREIGN KEY ("printJob_id") REFERENCES "pjh_printjobmodel" ("databaseId") ON
                DELETE CASCADE);

            UPDATE 'pjh_pluginmetadatamodel' SET value=7 WHERE
                key='databaseSchemeVersion';
        COMMIT;
        PRAGMA foreign_keys=on;
        """
        cursor.executescript(sql)

        connection.close()

        self._logger.info(" Successfully 6 -> 7")
        pass

    def _upgradeFrom5To6(self):
        self._logger.info(" Starting 5 -> 6")
        # What is changed:
        # - FilamentModel:
        # 	- renameing:
        # 		profileVendor -> vendor
        # 		spoolWeight -> weight
        #   (ALTER TABLE spo_spoolmodel RENAME COLUMN encloserTemperature to
        #   enclosureTemperature; not working SQLite did not support the ALTER TABLE
        #   RENAME COLUMN syntax before version 3.25.0.
        # 	see
        # 	    https://www.sqlitetutorial.net/sqlite-rename-column/#:~:text=SQLite%20did%20not%20support%20the,the%20version%20lower%20than%203.25.)

        connection = sqlite3.connect(self._databaseFileLocation)
        cursor = connection.cursor()

        sql = """
        PRAGMA foreign_keys=off;
        BEGIN TRANSACTION;

            UPDATE 'pjh_filamentmodel' SET toolId='total' where toolId is NULL;

            UPDATE 'pjh_pluginmetadatamodel' SET value=6 WHERE
                key='databaseSchemeVersion';
        COMMIT;
        PRAGMA foreign_keys=on;
        """
        cursor.executescript(sql)

        connection.close()
        self._logger.info(" Successfully 5 -> 6")
        pass

    def _upgradeFrom4To5(self):
        self._logger.info(" Starting 4 -> 5")
        # What is changed:
        # - FilamentModel:
        # 	- renameing:
        # 		profileVendor -> vendor
        # 		spoolWeight -> weight
        #   (ALTER TABLE spo_spoolmodel RENAME COLUMN encloserTemperature to
        #   enclosureTemperature; not working SQLite did not support the ALTER TABLE
        #   RENAME COLUMN syntax before version 3.25.0.
        # 	see
        # 	    https://www.sqlitetutorial.net/sqlite-rename-column/#:~:text=SQLite%20did%20not%20support%20the,the%20version%20lower%20than%203.25.)

        connection = sqlite3.connect(self._databaseFileLocation)
        cursor = connection.cursor()

        sql = """
        PRAGMA foreign_keys=off;
        BEGIN TRANSACTION;

            ALTER TABLE 'pjh_filamentmodel' RENAME TO 'pjh_filamentmodel_old';

            CREATE TABLE "pjh_filamentmodel" (
                "databaseId" INTEGER NOT NULL PRIMARY KEY,
                "created" DATETIME NOT NULL,
                "printJob_id" INTEGER NOT NULL,
                "vendor" VARCHAR(255),
                "diameter" REAL,
                "density" REAL,
                "material" VARCHAR(255),
                "spoolName" VARCHAR(255),
                "spoolCost" REAL,
                "spoolCostUnit" VARCHAR(255),
                "weight" REAL,
                "usedLength" REAL,
                "calculatedLength" REAL,
                "usedWeight" REAL,
                "usedCost" REAL,
                'toolId' VARCHAR(255),
                FOREIGN KEY ("printJob_id") REFERENCES "pjh_printjobmodel" ("databaseId")
                    ON DELETE CASCADE);

            INSERT INTO 'pjh_filamentmodel'
            (databaseId, created, printJob_id, vendor, diameter, density, material,
                spoolName, spoolCost, spoolCostUnit, weight, usedLength, calculatedLength,
                usedWeight, usedCost, toolId)
            SELECT databaseId, created, printJob_id, profileVendor, diameter, density,
                material, spoolName, spoolCost, spoolCostUnit, spoolWeight, usedLength,
                calculatedLength, usedWeight, usedCost, toolId
            FROM 'pjh_filamentmodel_old';

            DROP TABLE 'pjh_filamentmodel_old';

            UPDATE 'pjh_pluginmetadatamodel' SET value=5 WHERE
                key='databaseSchemeVersion';
        COMMIT;
        PRAGMA foreign_keys=on;
        """
        cursor.executescript(sql)

        connection.close()
        self._logger.info(" Successfully 4 -> 5")
        pass

    def _upgradeFrom3To4(self):
        self._logger.info(" Starting 3 -> 4")
        # What is changed:
        # - FilamentModel:
        # 	- add toolId = CharField(null=True) # since V4	--> old values must be total,
        # 	    because no information about single tool

        connection = sqlite3.connect(self._databaseFileLocation)
        cursor = connection.cursor()

        sql = """
        PRAGMA foreign_keys=off;
        BEGIN TRANSACTION;

            ALTER TABLE 'pjh_filamentmodel' ADD 'toolId' VARCHAR(255);
            UPDATE 'pjh_filamentmodel' SET toolId='total';

            UPDATE 'pjh_pluginmetadatamodel' SET value=4 WHERE
                key='databaseSchemeVersion';
        COMMIT;
        PRAGMA foreign_keys=on;
        """
        cursor.executescript(sql)

        connection.close()
        self._logger.info(" Successfully 3 -> 4")
        pass

    def _upgradeFrom2To3(self):
        self._logger.info(" Starting 2 -> 3")
        # What is changed:
        # - PrintJobModel:
        # 	- Add Column: slicerSettingsAsText

        connection = sqlite3.connect(self._databaseFileLocation)
        cursor = connection.cursor()

        sql = """
        PRAGMA foreign_keys=off;
        BEGIN TRANSACTION;

            ALTER TABLE 'pjh_printjobmodel' ADD 'slicerSettingsAsText' TEXT;

                UPDATE 'pjh_pluginmetadatamodel' SET value=3 WHERE
                    key='databaseSchemeVersion';
        COMMIT;
        PRAGMA foreign_keys=on;
        """
        cursor.executescript(sql)

        connection.close()
        self._logger.info(" Successfully 2 -> 3")
        pass

    def _upgradeFrom1To2(self):
        self._logger.info(" Starting 1 -> 2")
        # What is changed:
        # - PrintJobModel: Add Column fileOrigin
        # - FilamentModel: Several ColumnTypes were wrong
        connection = sqlite3.connect(self._databaseFileLocation)
        cursor = connection.cursor()

        sql = """
        PRAGMA foreign_keys=off;
        BEGIN TRANSACTION;

            ALTER TABLE 'pjh_printjobmodel' ADD 'fileOrigin' VARCHAR(255);

            ALTER TABLE 'pjh_filamentmodel' RENAME TO 'pjh_filamentmodel_old';
            CREATE TABLE "pjh_filamentmodel" (
                "databaseId" INTEGER NOT NULL PRIMARY KEY,
                "created" DATETIME NOT NULL,
                "printJob_id" INTEGER NOT NULL,
                "profileVendor" VARCHAR(255),
                "diameter" REAL,
                "density" REAL,
                "material" VARCHAR(255),
                "spoolName" VARCHAR(255),
                "spoolCost" VARCHAR(255),
                "spoolCostUnit" VARCHAR(255),
                "spoolWeight" REAL,
                "usedLength" REAL,
                "calculatedLength" REAL,
                "usedWeight" REAL,
                "usedCost" REAL,
                FOREIGN KEY ("printJob_id") REFERENCES "pjh_printjobmodel" ("databaseId")
                    ON DELETE CASCADE);

                INSERT INTO 'pjh_filamentmodel' (databaseId, created, printJob_id,
                    profileVendor, diameter, density, material, spoolName, spoolCost,
                    spoolCostUnit, spoolWeight, usedLength, calculatedLength, usedWeight,
                    usedCost)
                SELECT databaseId, created, printJob_id, profileVendor, diameter, density,
                    material, spoolName, spoolCost, spoolCostUnit, spoolWeight,
                    usedLength, calculatedLength, usedWeight, usedCost
                FROM 'pjh_filamentmodel_old';

                DROP TABLE 'pjh_filamentmodel_old';

                UPDATE 'pjh_pluginmetadatamodel' SET value=2 WHERE
                    key='databaseSchemeVersion';
        COMMIT;
        PRAGMA foreign_keys=on;
        """
        cursor.executescript(sql)

        connection.close()
        pass

    def _createDatabaseTables(self):
        self._database.connect(reuse_if_open=True)
        # MySQL/InnoDB really enforces the foreign keys (SQLite does not by default), so
        # the child tables have to be dropped first. peewee's drop_tables sorts by
        # dependency and drops in reverse, which is correct here; safe=True tolerates
        # tables that do not exist yet.
        self._database.drop_tables(MODELS, safe=True)
        self._database.create_tables(MODELS)

        PluginMetaDataModel.create(
            key=PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION,
            value=CURRENT_DATABASE_SCHEME_VERSION,
        )
        self._database.close()
        self._logger.info("Database tables created")

    ##################################################################### public functions

    def _assertSafeSQLIdentifier(self, identifier):
        """Guard for identifiers that end up in a raw SQL string instead of a bound
        parameter."""
        if not SAFE_SQL_IDENTIFIER_PATTERN.match(str(identifier)):
            raise ValueError("Unsafe SQL identifier: '" + str(identifier) + "'")
        return identifier

    def _isLostConnection(self, exception):
        """True when the exception means the connection died and a reconnect would
        help."""
        errorArgs = getattr(exception, "args", None)
        if (
            errorArgs
            and len(errorArgs) > 0
            and errorArgs[0] in LOST_CONNECTION_ERROR_CODES
        ):
            return True
        if (
            isinstance(exception, InterfaceError)
            and errorArgs
            and errorArgs[0] == DEAD_CONNECTION_ERROR_CODE
        ):
            return True
        errorMessage = str(exception).lower()
        for lostConnectionMessage in LOST_CONNECTION_MESSAGES:
            if lostConnectionMessage in errorMessage:
                return True
        return False

    def _closeDatabaseObject(self, database):
        """Hand every connection of this database object back.

        A pool's plain close() only returns the CALLING thread's connection; the ones
        other threads checked out stay open and the object keeps them even after it is
        replaced. close_all() is what actually empties it. Plain Sqlite/MySQL objects have
        no such method, hence the fallback.
        """
        if database == None:
            return
        try:
            closeAll = getattr(database, "close_all", None)
            if closeAll != None:
                closeAll()
            else:
                database.close()
        except Exception as e:
            self._logger.warning("Could not close database connection: " + str(e))

    @contextmanager
    def _connectionScope(self):
        """Hold a connection for the duration of the block, then give it back to the pool.

        Without this every worker thread keeps the slot it once checked out - peewee
        stores the connection in threading.local and autoconnect opens one silently - so
        the pool runs dry after max_connections threads have touched the database.

        Re-entrant: only the outermost scope on a thread closes. Nested calls
        (calculatePrintJobsStatisticByQuery -> loadPrintJobsByQuery) therefore share one
        connection instead of the inner one closing it under the outer one's feet.

        The database object is captured once on entry and only that local is used to
        close. Re-reading self._database in the finally would close a slot on the wrong
        object after a concurrent reconnect replaced it.
        """
        if self._database == None:
            self.connectToDatabase()
        database = self._database
        if database == None:
            # Nothing to hold open - let the operation fail with its own error.
            yield
            return

        depth = getattr(self._connectionDepth, "value", 0)
        self._connectionDepth.value = depth + 1
        try:
            if depth == 0 and database.is_closed() == True:
                database.connect(reuse_if_open=True)
            yield
        finally:
            self._connectionDepth.value = depth
            if depth == 0:
                try:
                    # close() raises while a transaction is open, which would bury the
                    # real exception on a rollback path.
                    if (
                        database.is_closed() == False
                        and database.in_transaction() == False
                    ):
                        database.close()
                except Exception as e:
                    self._logger.debug(
                        "Could not return the connection to the pool: " + str(e)
                    )

    def _materializePrintJobs(self, query, operationName):
        """Run the query and pull everything it needs while the connection is still held.

        Returning peewee's lazy ModelSelect made the caller trigger the query AFTER the
        connection had gone back to the pool. Worse, transformPrintJobModel reaches for
        filaments, temperatures and costs per job, so a page of N jobs fired 3N more
        queries outside any scope. Priming those caches here keeps all of it inside.
        """
        allPrintJobs = list(query)

        if len(allPrintJobs) > MATERIALIZE_WARNING_THRESHOLD:
            self._logger.warning(
                "'"
                + operationName
                + "' loaded "
                + str(len(allPrintJobs))
                + " print jobs into memory (threshold "
                + str(MATERIALIZE_WARNING_THRESHOLD)
                + ")"
            )

        for printJob in allPrintJobs:
            # Each of these memoises on the model, so the later call in the transformer
            # is a cache hit rather than another round trip.
            printJob.getFilamentModels()
            printJob.getTemperatureModels()
            printJob.getCosts()

        return allPrintJobs

    def _discardConnections(self, database):
        """Close the connection of this thread and the unused ones of the pool.

        The database object stays, and with it the connections other threads are using:
        they may be in the middle of a transaction.
        """
        try:
            if database.is_closed() == False:
                database.close()
            closeIdle = getattr(database, "close_idle", None)
            if closeIdle != None:
                closeIdle()
        except Exception as e:
            self._logger.debug("Could not close the lost connection: " + str(e))

    def _executeWithRetry(self, operation, operationName, patience=0, token=None):
        """Run a database operation, once more if the connection was lost.

        Only safe for single statements and for operations wrapped in their own atomic()
        block: the server rolls an interrupted transaction back, so the retry is a clean
        re-run rather than a partial duplicate. Never use this around a multi-statement
        sequence that is not inside a transaction. The connection can also break after the
        server stored everything, so an operation that inserts has to look first, see
        _savePrintJob().

        The connection scope sits INSIDE each attempt on purpose: each one works with the
        database that is in use by then, and nothing is held while waiting.

        Args:
            operation: Function that does the work.
            operationName: Name for the log.
            patience: Seconds to go on trying while the server is gone.
            token: The _databaseToken from when the id of a stored row was read. Closing
                the database, as new settings do, breaks the connections of other threads
                as well, and in the next database the id is another print job.

        Returns:
            What operation() returns.
        """
        giveUpAt = time.monotonic() + patience
        isRepeated = False
        while True:
            if token not in (None, self._databaseToken):
                raise RuntimeError("The database was changed during " + operationName)
            database = self._database
            try:
                with self._connectionScope():
                    return operation()
            except (OperationalError, InterfaceError) as e:
                isLost = self._isLostConnection(e)
                isGone = isLost or (e.args and e.args[0] == CANNOT_CONNECT_ERROR_CODE)
                if isLost and not isRepeated:
                    pause = 0
                elif isGone and time.monotonic() < giveUpAt:
                    pause = RECONNECT_PAUSE_SECONDS
                else:
                    raise
                self._logger.warning(
                    "No database connection during '%s', next attempt in %s seconds: %s",
                    operationName,
                    pause,
                    e,
                )
            self._discardConnections(database)
            time.sleep(pause)
            isRepeated = True

    def _read(self, operation, operationName):
        """Run a query for the browser; a message there tells if it fails.

        Without it a dialog stays open and a table empty, and nobody knows why. What
        writes to the database reports its failure itself.
        """
        try:
            return self._executeWithRetry(operation, operationName)
        except Exception as e:
            self._logger.error("Query '%s' failed: %s", operationName, e)
            # The statistic reads within a query of its own, which reports it then.
            if getattr(self._connectionDepth, "value", 0) == 0:
                self.sendErrorMessageToClient(
                    "PJH-DatabaseManager",
                    "Could not read from the database. See OctoPrint.log for details!",
                )
            raise

    def _runTransaction(self, database, write):
        """Run write() in a transaction, again if the server gave it up for another one.

        Never use this within another transaction, the server gives up all of it. As
        nothing of an attempt is left, write() has to start from the beginning each time.

        Returns:
            What write() returns.
        """
        attempt = 1
        while True:
            try:
                with database.atomic():
                    return write()
            except OperationalError as e:
                isConflict = e.args and e.args[0] in TRANSACTION_CONFLICT_ERROR_CODES
                if not isConflict or attempt == TRANSACTION_ATTEMPTS:
                    raise
                self._logger.warning(
                    "The database server gave up attempt %s of %s: %s",
                    attempt,
                    TRANSACTION_ATTEMPTS,
                    e,
                )
            time.sleep(attempt * TRANSACTION_PAUSE_SECONDS)
            attempt += 1

    def _sanitizeRowForStrictDatabase(self, model, rowDict):
        """Make the values of a row acceptable to MySQL.

        An unknown number can be an empty string: the browser sends one for every empty
        field, and SQLite, which does not enforce column types, has stored them. MySQL
        rejects that with "Incorrect double value: ''". Empty strings in numeric and date
        fields therefore become NULL, which is what they always meant.
        """
        for field in model._meta.sorted_fields:
            fieldName = field.name
            if fieldName not in rowDict:
                continue
            value = rowDict[fieldName]
            if isinstance(value, str) == False or value.strip() != "":
                continue
            if isinstance(
                field, (FloatField, IntegerField, DecimalField, DateTimeField, DateField)
            ):
                rowDict[fieldName] = None
        return rowDict

    def _buildDatabaseConnection(self, databaseSettings=None, pooled=True):
        """Create the peewee database object matching the given (or the current) settings.

        The object is NOT bound to the models and is not stored on self. Callers that want
        a throwaway connection can therefore use it without touching global state.

        pooled=False returns an unpooled MySQL connection. A pool is worth its overhead
        only for the long-lived connection; building one per request means every
        short-lived reader opens its own pool, and those connections compete with the live
        pool for the server's connection slots. It waits for the server without a limit:
        a statement of an import or a scheme upgrade may take long.
        """
        if databaseSettings == None:
            databaseSettings = self._databaseSettings

        if databaseSettings.useExternal == False:
            # check_same_thread is an sqlite3 kwarg. peewee forwards unknown kwargs
            # straight to the driver, so it must never reach the MySQL branch.
            return SqliteDatabase(databaseSettings.fileLocation, check_same_thread=False)

        databaseType = databaseSettings.type
        if databaseType != SettingsKeys.KEY_DATABASE_TYPE_MYSQL:
            raise ValueError(
                "Unsupported external database type: '" + str(databaseType) + "'"
            )

        # charset is set explicitly: MySQL's default "utf8" is 3-byte and cannot store
        # emoji in file names or notes.
        if pooled == False:
            return MySQLDatabase(
                databaseSettings.name,
                user=databaseSettings.user,
                password=databaseSettings.password,
                host=databaseSettings.host,
                port=int(databaseSettings.port),
                charset="utf8mb4",
            )

        # Pooled, because stale_timeout recycles connections before MySQL's wait_timeout
        # (or a router's NAT timeout) drops them, which is the usual "MySQL server has
        # gone away".
        #
        # timeout is what keeps a burst of parallel requests from failing: without it
        # peewee raises MaxConnectionsExceeded the moment all slots are busy, even though
        # they are handed back microseconds later. With it the thread waits for a free
        # slot instead. Only works because _connectionScope actually returns connections -
        # a waiter would otherwise just wait out the timeout.
        return PooledMySQLDatabase(
            databaseSettings.name,
            user=databaseSettings.user,
            password=databaseSettings.password,
            host=databaseSettings.host,
            port=int(databaseSettings.port),
            max_connections=POOL_MAX_CONNECTIONS,
            stale_timeout=280,
            timeout=POOL_WAIT_TIMEOUT_IN_SECONDS,
            connect_timeout=SERVER_CONNECT_TIMEOUT,
            read_timeout=SERVER_READ_TIMEOUT,
            write_timeout=SERVER_WRITE_TIMEOUT,
            charset="utf8mb4",
        )

    def _buildConnectionToLook(self, databaseSettings):
        """Create a connection to look at a database, e.g. to test it.

        It gives up on a port that accepts connections but never answers, which would
        otherwise keep the request waiting for ever.
        """
        database = self._buildDatabaseConnection(databaseSettings, pooled=False)
        if isinstance(database, MySQLDatabase):
            database.connect_params.update(
                connect_timeout=LOOK_CONNECT_TIMEOUT, read_timeout=LOOK_READ_TIMEOUT
            )
        return database

    @staticmethod
    def _isLocalFileMissing(databaseSettings):
        """Whether the settings describe a local database that does not exist yet;
        connecting would make an empty file."""
        return databaseSettings.useExternal == False and not os.path.isfile(
            databaseSettings.fileLocation
        )

    def connectToDatabase(self, sendErrorPopUp=True):
        """(Re)build the connection from the current settings and bind the models to
        it."""
        try:
            with self._connectionRebuildLock:
                # The outgoing object still owns every socket its pool handed out, and
                # nothing collects those once the reference is dropped - so close it
                # explicitly instead of leaking a whole pool per reconnect.
                previousDatabase = self._database
                self._databaseToken = object()
                self._database = self._buildDatabaseConnection()
                DatabaseManager.db = self._database
                self._database.bind(MODELS)
                self._database.connect(reuse_if_open=True)
                if previousDatabase != None and previousDatabase is not self._database:
                    self._closeDatabaseObject(previousDatabase)
            return True
        except Exception as e:
            self._logger.error(
                "Could not connect to database " + str(self._databaseSettings)
            )
            self._logger.exception(e)
            if sendErrorPopUp == True and self.sendErrorMessageToClient != None:
                self.sendErrorMessageToClient(
                    "PJH-DatabaseManager",
                    "Could not connect to the database. See OctoPrint.log for details!",
                )
            return False

    def closeDatabase(self):
        """Close the database and all pooled connections."""
        # close_all(), not close(): see _closeDatabaseObject. on_settings_save closes and
        # rebuilds the database, so a plain close() here leaked a pool per settings save.
        # The token first: what breaks by closing must not start again.
        self._databaseToken = object()
        self._closeDatabaseObject(self._database)

    def releaseThreadConnection(self):
        """Give back a connection this thread holds outside any _connectionScope.

        peewee's autoconnect opens a connection silently for any query that runs outside a
        scope, and the thread then keeps it in threading.local for ever. On a long-lived
        thread like OctoPrint's event dispatcher that connection idles for hours until
        MySQL (or a router) drops it, and the next query on the thread fails with "server
        has gone away". Returning it to the pool means the next checkout gets a pinged,
        live one.

        A no-op while a scope is active on this thread or a transaction is open.
        """
        if getattr(self._connectionDepth, "value", 0) != 0:
            return
        database = self._database
        if database == None:
            return
        try:
            if database.is_closed() == False and database.in_transaction() == False:
                database.close()
        except Exception as e:
            # A dead connection may refuse to close cleanly - it is gone either way.
            self._logger.debug("Could not release the thread's connection: " + str(e))

    def isSchemeUpgradeNeeded(self):
        """Return whether the external database still waits for its scheme upgrade.

        Another instance that shares the database may have upgraded it since the start, so
        the version is read again until then.
        """
        if self._schemeUpgradeNeeded:
            try:
                schemeVersion = self._executeWithRetry(
                    lambda: (
                        PluginMetaDataModel.get(
                            PluginMetaDataModel.key
                            == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
                        ).value
                    ),
                    "isSchemeUpgradeNeeded",
                )
                self._schemeUpgradeNeeded = (
                    int(schemeVersion) < CURRENT_DATABASE_SCHEME_VERSION
                )
            except Exception as e:
                self._logger.warning("Could not read the scheme version: %s", e)
        return self._schemeUpgradeNeeded

    def _localDatabaseSettings(self):
        """The settings of the local database file, whichever database is in use."""
        localSettings = copy.copy(self._databaseSettings)
        localSettings.useExternal = False
        localSettings.type = SettingsKeys.KEY_DATABASE_TYPE_SQLITE
        localSettings.fileLocation = self._databaseFileLocation
        return localSettings

    def getDatabaseSettings(self):
        """Return a copy of the database settings."""
        # A copy, because callers back up / mutate / restore these settings. With a shared
        # object the "backup" would be mutated too and the restore would be a no-op.
        return copy.copy(self._databaseSettings)

    def assignNewDatabaseSettings(self, databaseSettings):
        """Use new database settings; they apply on the next connect."""
        self._databaseSettings = databaseSettings
        if databaseSettings.useExternal == False:
            self._databaseFileLocation = databaseSettings.fileLocation

    def setInstanceName(self, instanceName):
        """Set the name of this OctoPrint instance in a shared database."""
        self._instanceName = instanceName if instanceName != None else ""

    def getInstanceName(self):
        """Return the name of this OctoPrint instance."""
        return self._instanceName

    def testDatabaseConnection(self, databaseSettings):
        """Try the given settings without disturbing the live connection.

        Returns None on success, otherwise an error message.
        """
        # The candidate connection is built, used and discarded locally. Nothing is bound
        # and nothing is stored on self, so the live connection is untouched even on
        # failure.
        errorMessage = None
        if self._isLocalFileMissing(databaseSettings):
            return None
        try:
            testDatabase = self._buildConnectionToLook(databaseSettings)
            testDatabase.connect(reuse_if_open=True)
            testDatabase.close()
        except Exception as e:
            self._logger.warning("Test database-connection failed: " + str(e))
            errorMessage = classifyConnectionError(
                e,
                N_("Could not connect to the database. See octoprint.log for details."),
            )
        return errorMessage

    def _readSchemeVersionAndJobCounts(self, databaseSettings):
        """Read scheme version, job count, the number of this instance's jobs and of those
        a replace deletes over a short-lived, UNBOUND connection.

        The own jobs are only counted in an external database with the current scheme, an
        older one may not have the columns.

        Deliberately raw SQL instead of the ORM: peewee's Model.bind writes the
        class-level _meta.database, which every OctoPrint worker thread shares. Reading
        through the models would mean rebinding them, and a request running concurrently
        in another thread would then silently execute against this database instead of the
        configured one. _ownPrintJobIds() names the database in its query instead.
        """
        schemeVersion = None
        jobCount = None
        ownJobCount = None
        replaceJobCount = None
        if self._isLocalFileMissing(databaseSettings):
            return (schemeVersion, jobCount, ownJobCount, replaceJobCount)

        metaDataTableName = self._assertSafeSQLIdentifier(
            PluginMetaDataModel._meta.table_name
        )
        printJobTableName = self._assertSafeSQLIdentifier(PrintJobModel._meta.table_name)

        database = self._buildConnectionToLook(databaseSettings)
        try:
            database.connect(reuse_if_open=True)

            # Both differ per backend: "?" vs "%s", and "key" quoted as "key" vs `key`.
            placeholder = database.param
            keyColumnName = database.quote[0] + "key" + database.quote[1]

            try:
                cursor = database.execute_sql(
                    "SELECT value FROM "
                    + metaDataTableName
                    + " WHERE "
                    + keyColumnName
                    + " = "
                    + placeholder,
                    (PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION,),
                )
                row = cursor.fetchone()
                if row != None:
                    schemeVersion = int(row[0])

                cursor = database.execute_sql("SELECT COUNT(*) FROM " + printJobTableName)
                jobCount = cursor.fetchone()[0]

                if (
                    databaseSettings.useExternal
                    and schemeVersion == CURRENT_DATABASE_SCHEME_VERSION
                ):
                    ownJobCount = len(self._ownPrintJobIds(database))
                    replaceJobCount = len(self._deletablePrintJobIds(database))
            except Exception as e:
                # A table that does not exist yet means "no data", not a failure.
                if self._isMissingTableError(str(e)) == False:
                    raise
        finally:
            try:
                database.close()
            except Exception:
                pass

        return (schemeVersion, jobCount, ownJobCount, replaceJobCount)

    def loadDatabaseMetaInformations(self, databaseSettings=None):
        """Report scheme version and job count for the local and (if configured) external
        database.

        databaseSettings: candidate external settings to probe, or None to use the stored
            ones.

        This runs when the settings are opened, concurrently with history queries in other
        worker threads, so it must never rebind the global models. See
        _readSchemeVersionAndJobCounts.
        """
        result = {
            "success": True,
            "errorMessage": None,
            # The database in use, not the one the argument describes.
            "activeDatabase": (
                "external" if self._databaseSettings.useExternal else "internal"
            ),
            "schemeVersionFromPlugin": CURRENT_DATABASE_SCHEME_VERSION,
            "localSchemeVersion": None,
            "localJobCount": None,
            # why there are none, also when the external database is selected
            "localErrorMessage": None,
            "externalSchemeVersion": None,
            "externalJobCount": None,
            # stored under the name of this instance
            "externalOwnJobCount": None,
            # deleted by an import that replaces: also those without a name
            "externalReplaceJobCount": None,
            "schemeUpgradeNeeded": self._schemeUpgradeNeeded,
            "instanceName": self._instanceName,
        }

        currentSettings = self._databaseSettings
        externalSettings = (
            databaseSettings if databaseSettings != None else copy.copy(currentSettings)
        )

        # --- local SQLite
        try:
            (result["localSchemeVersion"], result["localJobCount"], _, _) = (
                self._readSchemeVersionAndJobCounts(self._localDatabaseSettings())
            )
        except Exception as e:
            self._logger.warning("Could not read local database meta data: " + str(e))
            result["localErrorMessage"] = N_("Could not read the local database.")
            if externalSettings.useExternal == False:
                result["success"] = False
                result["errorMessage"] = result["localErrorMessage"]

        # --- external database, only when one is configured
        if externalSettings.useExternal == True:
            try:
                (
                    result["externalSchemeVersion"],
                    result["externalJobCount"],
                    result["externalOwnJobCount"],
                    result["externalReplaceJobCount"],
                ) = self._readSchemeVersionAndJobCounts(externalSettings)
            except Exception as e:
                result["success"] = False
                result["errorMessage"] = classifyConnectionError(
                    e, N_("Could not read external database meta data.")
                )
                self._logger.warning(
                    "Could not read external database meta data: " + str(e)
                )

        return result

    # datapasePath '/Users/o0632/Library/Application
    # Support/OctoPrint/data/PrintJobHistoryExtended'
    def initDatabase(self, databasePath, sendErrorMessageToClient, databaseSettings=None):
        """Open the database and create or upgrade its schema.

        Args:
            databasePath: Folder of the local database file.
            sendErrorMessageToClient: Callback that shows errors in the UI.
            databaseSettings: Connection settings; None for the local database.
        """
        self._logger.info("Init DatabaseManager")
        self.sendErrorMessageToClient = sendErrorMessageToClient
        self._databasePath = databasePath
        self._databaseFileLocation = os.path.join(
            databasePath, "printJobHistoryExtended.db"
        )

        if databaseSettings == None:
            databaseSettings = DatabaseManager.DatabaseSettings()
        databaseSettings.baseFolder = databasePath
        databaseSettings.fileLocation = self._databaseFileLocation
        self._databaseSettings = databaseSettings

        if databaseSettings.useExternal == True:
            self._logger.info("Using external database: " + str(databaseSettings))
        else:
            self._logger.info("Using database in: " + str(self._databaseFileLocation))

        import logging

        logger = logging.getLogger("peewee")
        # we need only the single logger without parent
        logger.parent = None
        # logger.addHandler(logging.StreamHandler())
        # activate SQL logging on PEEWEE side and on PLUGIN side

        # logger.setLevel(logging.DEBUG)
        # self._sqlLogger.setLevel(logging.DEBUG)
        self.showSQLLogging(self.sqlLoggingEnabled)

        # This runs again at every reconnect. Only the own handler is replaced: other
        # plugins log through peewee's logger as well.
        for handler in list(logger.handlers):
            if isinstance(handler, WrappedLoggingHandler):
                logger.removeHandler(handler)
        logger.addHandler(WrappedLoggingHandler(self._sqlLogger))

        self._createDatabase(FORCE_CREATE_TABLES)

        pass

    def showSQLLogging(self, enabled):
        """Switch the logging of peewee's SQL statements on or off."""
        import logging

        # initDatabase() sets it again, also at a reconnect.
        self.sqlLoggingEnabled = enabled
        logger = logging.getLogger("peewee")

        if enabled:
            logger.setLevel(logging.DEBUG)
            self._sqlLogger.setLevel(logging.DEBUG)
        else:
            logger.setLevel(logging.ERROR)
            self._sqlLogger.setLevel(logging.ERROR)

    def backupDatabaseFile(self, backupFolder):
        """Copy the local database file to a backup folder; skipped for external
        databases.
        """
        # A file copy only makes sense for the local SQLite file. An external database is
        # backed up with the server's own tools (mysqldump).
        if self._databaseSettings.useExternal == True:
            self._logger.warning(
                "No database file backup created, because an external database is in use."
            )
            return None

        now = datetime.datetime.now()
        currentDate = now.strftime("%Y%m%d-%H%M")
        currentSchemeVersion = "unknown"
        try:
            currentSchemeVersion = PluginMetaDataModel.get(
                PluginMetaDataModel.key == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
            )
            if currentSchemeVersion != None:
                currentSchemeVersion = str(currentSchemeVersion.value)
        except Exception as e:
            self._logger.exception("Could not read databasescheme version:" + str(e))
        backupDatabaseFileName = (
            "printJobHistoryExtended-backup-V"
            + currentSchemeVersion
            + "-"
            + currentDate
            + ".db"
        )
        backupDatabaseFilePath = self._backupUpToDate(
            backupFolder, backupDatabaseFileName
        )
        if backupDatabaseFilePath == None:
            backupDatabaseFilePath = os.path.join(
                backupFolder,
                FileNames.unusedFileName(backupFolder, backupDatabaseFileName),
            )
            try:
                self._copySQLiteFile(self._databaseFileLocation, backupDatabaseFilePath)
            except Exception:
                # Half a copy must not pass for the backup of this minute.
                if os.path.exists(backupDatabaseFilePath):
                    os.remove(backupDatabaseFilePath)
                raise
            self._logger.info(
                "Backup of printjobhistoryextended database created '"
                + backupDatabaseFilePath
                + "'"
            )
        else:
            self._logger.warning(
                "Backup of printjobhistoryextended database ('"
                + backupDatabaseFilePath
                + "') is already present. No backup created."
            )
        return backupDatabaseFilePath

    def _backupUpToDate(self, backupFolder, backupFileName):
        """Path of the newest backup of this name, or None if there is none or the
        database file was written since."""
        newest = None
        base, extension = os.path.splitext(backupFileName)
        number = 1
        candidate = os.path.join(backupFolder, backupFileName)
        while os.path.exists(candidate):
            newest = candidate
            number += 1
            candidate = os.path.join(backupFolder, f"{base}-{number}{extension}")
        if newest is None or os.path.getmtime(newest) <= os.path.getmtime(
            self._databaseFileLocation
        ):
            return None
        return newest

    @staticmethod
    def _copySQLiteFile(sourcePath, targetPath):
        """Copy a SQLite database with SQLite's backup API, all of it or nothing.

        A plain file copy ignores other connections: it could come out torn, and copied
        over a database in use it would be damaged by their next write. The source is
        opened read-only, so a missing one is an error and not created.
        """
        giveUpAt = time.monotonic() + COPY_TIMEOUT

        def waitForOthers(status, _remaining, _total):
            if status != SQLITE_DONE and time.monotonic() > giveUpAt:
                raise sqlite3.OperationalError("database is busy")

        sourceUri = pathlib.Path(os.path.abspath(sourcePath)).as_uri() + "?mode=ro"
        with (
            closing(sqlite3.connect(sourceUri, uri=True, timeout=1)) as source,
            closing(sqlite3.connect(targetPath, timeout=1)) as target,
        ):
            source.backup(target, progress=waitForOthers)

    def readLocalDatabaseSnapshot(self):
        """Return the content of the local database file for a download.

        Taken with _copySQLiteFile(), so nobody gets a half-written database.

        Returns:
            The bytes, or None if there is no local database file.
        """
        if not os.path.isfile(self._databaseFileLocation):
            return None
        with tempfile.TemporaryDirectory() as folder:
            snapshotFile = os.path.join(folder, "snapshot.db")
            self._copySQLiteFile(self._databaseFileLocation, snapshotFile)
            with open(snapshotFile, "rb") as snapshot:
                return snapshot.read()

    def _createDatabase(self, forceCreateTables):
        if self.connectToDatabase() == False:
            return

        if forceCreateTables:
            self._logger.info("Creating new database-tables, because FORCE == TRUE!")
            self._createDatabaseTables()
        else:
            # check, if we need an scheme upgrade
            self._logger.info("Check if database-scheme upgrade needed.")
            self._createOrUpgradeSchemeIfNecessary()
        self._logger.info("Done DatabaseManager.createDatabase")

    def copyPrintJobDataToExternalDatabase(self, databaseSettings):
        """Copy the local print jobs into the external database, one copy at a time.

        The lock only excludes a second copy (a double-clicked button, or two admins):
        both contenders take it. It does NOT protect concurrent readers - see the hazard
        note on _copyPrintJobDataToExternalDatabase.
        """
        if self._copyDatabaseLock.acquire(blocking=False) == False:
            self._logger.warning(
                "A database copy is already running, ignoring the second request"
            )
            return {
                "success": False,
                "errorMessage": "A database copy is already running.",
                "copiedJobCount": 0,
                "totalJobCountAfterCopy": None,
            }
        try:
            return self._copyPrintJobDataToExternalDatabase(databaseSettings)
        finally:
            self._copyDatabaseLock.release()

    def _copyPrintJobDataToExternalDatabase(self, databaseSettings):
        """Copy every print job (and its filaments, temperatures and costs) from the local
        SQLite database into the configured external database.

        HAZARD: this rebinds the global MODELS. peewee's Model.bind writes the class-level
            _meta.database, which every OctoPrint worker thread shares, so for the
            duration of the copy a request running in another thread executes against
            whichever database is bound here rather than the configured one. A print
            finishing mid-copy can therefore be written to the wrong database.

        This is tolerated only because the copy is a manual, one-off migration step that
        an admin triggers from the settings dialog. Do NOT copy this pattern:
        loadDatabaseMetaInformations shows the right way, reading over a short-lived
        connection that is never bound.

        The print job ids are NOT preserved: on a shared database instance A's id 47 would
        collide with instance B's. MySQL assigns new ids and the child rows are remapped
        onto them.

        The copy is additive: the external database is never emptied, because it may
        already hold the print jobs of other OctoPrint instances. Only the tables that do
        not exist yet are created. Jobs that are already there are skipped: those recorded
        under a former name of this instance stay when its print jobs are deleted.

        Deliberately NOT wrapped in _connectionScope: this manages its own connections and
        swaps self._database while it runs, so a scope would capture and close the wrong
        object. _copyDatabaseLock already serialises it.

        Snapshot images are files on this instance and are not copied.
        """
        result = {
            "success": False,
            "errorMessage": None,
            "copiedJobCount": 0,
            "skippedJobCount": 0,
            "totalJobCountAfterCopy": None,
        }

        backupDatabaseSettings = self._databaseSettings
        backupDatabase = self._database

        try:
            # ---------- phase A: read everything from the local SQLite database
            self._databaseSettings = self._localDatabaseSettings()

            if self.connectToDatabase(sendErrorPopUp=False) == False:
                result["errorMessage"] = "Could not connect to the local database."
                return result

            # Materialise before closing: a peewee select() is lazy and would otherwise be
            # evaluated against the external database.
            # recurse=False keeps the foreign keys as plain ids instead of nested objects.
            allJobs = [
                self._sanitizeRowForStrictDatabase(
                    PrintJobModel, model_to_dict(job, backrefs=False, recurse=False)
                )
                for job in PrintJobModel.select()
            ]
            allFilaments = [
                self._sanitizeRowForStrictDatabase(
                    FilamentModel, model_to_dict(filament, backrefs=False, recurse=False)
                )
                for filament in FilamentModel.select()
            ]
            allTemperatures = [
                self._sanitizeRowForStrictDatabase(
                    TemperatureModel,
                    model_to_dict(temperature, backrefs=False, recurse=False),
                )
                for temperature in TemperatureModel.select()
            ]
            allCosts = [
                self._sanitizeRowForStrictDatabase(
                    CostModel, model_to_dict(cost, backrefs=False, recurse=False)
                )
                for cost in CostModel.select()
            ]
            self.closeDatabase()

            self._logger.info(
                "Copying " + str(len(allJobs)) + " print jobs to the external database"
            )

            # ---------- phase B: write them to the external database
            externalSettings = copy.copy(databaseSettings)
            externalSettings.useExternal = True
            self._databaseSettings = externalSettings

            if self.connectToDatabase(sendErrorPopUp=False) == False:
                result["errorMessage"] = "Could not connect to the external database."
                return result

            # NOT _createDatabaseTables(): that drops the tables first, which would delete
            # the print jobs of every other instance sharing this database. safe=True
            # creates only what is missing and leaves existing data untouched.
            self._database.create_tables(MODELS, safe=True)
            if (
                PluginMetaDataModel.get_or_none(
                    PluginMetaDataModel.key
                    == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
                )
                == None
            ):
                PluginMetaDataModel.create(
                    key=PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION,
                    value=CURRENT_DATABASE_SCHEME_VERSION,
                )

            # Two instances with the same name would mix their print jobs.
            ownJobCount = len(self._ownPrintJobIds(self._database))
            if ownJobCount > 0:
                result["errorMessage"] = (
                    "The external database already holds "
                    + str(ownJobCount)
                    + " print job(s) of '"
                    + self._instanceName
                    + "'. If they are from this OctoPrint, delete them first to copy "
                    "again. If they are from another OctoPrint, give this one a "
                    "different name."
                )
                return result

            # One transaction for the whole copy: InnoDB actually enforces the foreign
            # keys, so a half-finished copy would leave orphaned child rows behind.
            with self._database.atomic():
                printJobIdMapping = {}
                existingJobs = self._readJobIdentities(self._database)
                for jobDict in allJobs:
                    oldDatabaseId = jobDict.pop("databaseId")
                    if StringUtils.isEmpty(jobDict.get("instanceName")) == True:
                        jobDict["instanceName"] = self._instanceName
                    if self._isJobAmong(existingJobs, jobDict):
                        result["skippedJobCount"] += 1
                        continue
                    newDatabaseId = PrintJobModel.insert(jobDict).execute()
                    printJobIdMapping[oldDatabaseId] = newDatabaseId

                for childRows, childModel in (
                    (allFilaments, FilamentModel),
                    (allTemperatures, TemperatureModel),
                    (allCosts, CostModel),
                ):
                    remappedRows = []
                    for childRow in childRows:
                        childRow.pop("databaseId", None)
                        oldPrintJobId = childRow.get("printJob")
                        if oldPrintJobId not in printJobIdMapping:
                            # Orphaned row in the source database, nothing to attach it
                            # to, or its job was skipped.
                            continue
                        childRow["printJob"] = printJobIdMapping[oldPrintJobId]
                        remappedRows.append(childRow)

                    # Chunked, so a few thousand rows do not exceed max_allowed_packet.
                    for rowBatch in chunked(remappedRows, 100):
                        childModel.insert_many(list(rowBatch)).execute()

                result["copiedJobCount"] = len(printJobIdMapping)

            result["totalJobCountAfterCopy"] = PrintJobModel.select().count()

            self.closeDatabase()
            result["success"] = True
            self._logger.info(
                "Copied "
                + str(result["copiedJobCount"])
                + " print jobs to the external database"
            )

        except Exception as e:
            result["errorMessage"] = (
                "Could not copy print job data to the external database."
            )
            self._logger.error("Could not copy print job data to the external database")
            self._logger.exception(e)
        finally:
            # Restore the live connection whatever happened.
            try:
                self.closeDatabase()
            except Exception:
                pass
            self._databaseSettings = backupDatabaseSettings
            self._database = backupDatabase
            if self._database != None:
                self._database.bind(MODELS)
                DatabaseManager.db = self._database

        return result

    @staticmethod
    def _readJobIdentities(database):
        """What tells the print jobs in a database apart: name of the instance and of the
        file, and the second the print started."""
        rows = PrintJobModel.select(
            PrintJobModel.instanceName,
            PrintJobModel.fileName,
            PrintJobModel.printStartDateTime,
        ).tuples()
        return {
            (instanceName, fileName, DatabaseManager._withoutFraction(start))
            for instanceName, fileName, start in rows.execute(database)
        }

    @staticmethod
    def _isJobAmong(identities, jobDict):
        """Whether a print job is among those of _readJobIdentities()."""
        start = DatabaseManager._withoutFraction(jobDict["printStartDateTime"])
        starts = [start]
        if isinstance(start, datetime.datetime):
            # MySQL stores whole seconds, some servers round a fraction up.
            second = datetime.timedelta(seconds=1)
            starts += [start + second, start - second]
        return any(
            (jobDict["instanceName"], jobDict["fileName"], candidate) in identities
            for candidate in starts
        )

    @staticmethod
    def _withoutFraction(value):
        # SQLite hands a time it cannot read out as text.
        if isinstance(value, datetime.datetime):
            return value.replace(microsecond=0)
        return value

    def getDatabase(self):
        """Return the peewee database object."""
        return self._database

    def getDatabaseFileLocation(self):
        """Return the path of the local database file."""
        return self._databaseFileLocation

    def reCreateLocalDatabase(self):
        """Empty the local database file, whichever database is in use.

        Returns:
            A dict with ``success``, ``errorMessage`` and ``deletedJobCount``.
        """
        result = {"success": False, "errorMessage": None, "deletedJobCount": 0}
        try:
            database = self._buildDatabaseConnection(self._localDatabaseSettings())
            with database.connection_context(), database.atomic():
                jobCount = 0
                if database.table_exists(PrintJobModel):
                    jobCount = PrintJobModel.select().count(database)
                # drop_tables() and create_tables() would act on the database the models
                # are bound to, which is the one in use.
                for model in reversed(MODELS):
                    SchemaManager(model, database).drop_all()
                for model in MODELS:
                    SchemaManager(model, database).create_all()
                PluginMetaDataModel.insert(
                    key=PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION,
                    value=CURRENT_DATABASE_SCHEME_VERSION,
                ).execute(database)
            result["success"] = True
            result["deletedJobCount"] = jobCount
            self._logger.info("Local database emptied")
        except Exception as e:
            result["errorMessage"] = "Could not empty the local database."
            self._logger.exception(e)
        return result

    def _ownPrintJobIds(self, database):
        """Ids of this instance's print jobs in a database.

        The names are compared here as well: to MySQL they are the same when they differ
        only in case, accents or trailing spaces, but those are other instances.
        """
        rows = (
            PrintJobModel.select(PrintJobModel.databaseId, PrintJobModel.instanceName)
            .where(PrintJobModel.instanceName == self._instanceName)
            .tuples()
            .execute(database)
        )
        return [databaseId for databaseId, name in rows if name == self._instanceName]

    def _deletablePrintJobIds(self, database):
        """Ids of the print jobs this instance may delete from an external database.

        Its own ones and those without a name, which belong to no instance. The names are
        compared here, see _ownPrintJobIds().
        """
        rows = (
            PrintJobModel.select(PrintJobModel.databaseId, PrintJobModel.instanceName)
            .tuples()
            .execute(database)
        )
        return [
            databaseId
            for databaseId, name in rows
            if name == self._instanceName or StringUtils.isEmpty(name)
        ]

    def deleteOwnPrintJobs(self, databaseSettings):
        """Delete this instance's print jobs and those without an instance name from an
        external database.

        The database may be shared, so the jobs of other instances stay. The connection
        is not bound to the models: requests running meanwhile keep using the database in
        use.

        Args:
            databaseSettings: Settings of the external database.

        Returns:
            A dict with ``success``, ``errorMessage`` and ``deletedJobCount``.
        """
        result = {"success": False, "errorMessage": None, "deletedJobCount": 0}
        if StringUtils.isEmpty(self._instanceName):
            result["errorMessage"] = "This OctoPrint instance has no name."
            return result

        try:
            database = self._buildDatabaseConnection(databaseSettings, pooled=False)

            def delete():
                ids = self._deletablePrintJobIds(database)
                self._deletePrintJobsWithRows(database, ids)
                return len(ids)

            with database.connection_context():
                result["deletedJobCount"] = self._runTransaction(database, delete)
            result["success"] = True
            self._logger.info(
                "Deleted %s print jobs of '%s' or without an instance name from the "
                "external database",
                result["deletedJobCount"],
                self._instanceName,
            )
        except Exception as e:
            result["errorMessage"] = (
                "Could not delete the print jobs from the external database."
            )
            self._logger.exception(e)
        return result

    @staticmethod
    def _deletePrintJobsWithRows(database, printJobIds):
        for ids in chunked(printJobIds, DELETE_BATCH_SIZE):
            for key in (
                FilamentModel.printJob,
                TemperatureModel.printJob,
                CostModel.printJob,
                PrintJobModel.databaseId,
            ):
                key.model.delete().where(key.in_(ids)).execute(database)

    ########################################################   IMPORT INTO DATABASE IN USE

    # Within the import a print job is a pair: its values, and for each model that refers
    # to it the list of its rows.

    def importPrintJobs(self, printJobs, mode, onProgress=None):
        """Import print jobs read from a CSV file into the database in use.

        Args:
            printJobs: List of PrintJobModel, none of them stored yet.
            mode: ``replace`` or ``append``, see _writeImport().
            onProgress: Called with the number of each job before it is written.

        Returns:
            A dict with ``success``, ``errorMessage``, ``importedPrintJobCount``,
            ``skippedExistingCount`` and ``skippedOtherInstanceCount``.
        """

        def rowOf(model):
            return model_to_dict(model, backrefs=False, recurse=False)

        jobs = [
            (
                rowOf(printJob),
                {
                    FilamentModel: [rowOf(f) for f in printJob.getFilamentModels()],
                    TemperatureModel: [rowOf(t) for t in printJob.getTemperatureModels()],
                    CostModel: [rowOf(printJob.getCosts())]
                    if printJob.getCosts()
                    else [],
                },
            )
            for printJob in printJobs
        ]
        return self._runImport(lambda: self._writeImport(jobs, mode, onProgress))

    def restoreFromSQLiteFile(self, uploadedFilePath, mode):
        """Import a database file of this plugin into the local database.

        Replace makes the file the new database, upgraded to the current scheme if it is
        older. Append adds its print jobs, see _writeImport(). The file itself is only
        read.

        Args:
            uploadedFilePath: Path of the file.
            mode: ``replace`` or ``append``.

        Returns:
            A dict as from importPrintJobs().
        """
        return self._runImport(lambda: self._importSQLiteFile(uploadedFilePath, mode))

    def importMySQLDatabaseDump(self, dumpText, mode):
        """Import a dump of exportMySQLDatabaseDump() into the external database.

        Args:
            dumpText: Content of the dump.
            mode: ``replace`` or ``append``, see _writeImport().

        Returns:
            A dict as from importPrintJobs().
        """

        def importDump():
            if (
                self._databaseSettings.useExternal == False
                or self._databaseSettings.type != SettingsKeys.KEY_DATABASE_TYPE_MYSQL
            ):
                raise ImportRefusedError(
                    "A SQL dump can only be imported into an external MySQL / MariaDB "
                    "database."
                )
            rows = SQLDump.readDump(dumpText, MODELS, CURRENT_DATABASE_SCHEME_VERSION)
            return self._writeImport(self._jobsFromRows(rows), mode)

        return self._runImport(importDump)

    def loadPrintJobStarts(self):
        """Return when the print jobs in the database in use started, as a set."""
        query = PrintJobModel.select(PrintJobModel.printStartDateTime).tuples()
        starts = self._executeWithRetry(lambda: list(query), "loadPrintJobStarts")
        # SQLite hands a time it cannot read out as text.
        return {start for (start,) in starts if isinstance(start, datetime.datetime)}

    def _runImport(self, importJobs):
        # The counts importJobs() returns as result, or why it could not be done.
        result = {
            "success": False,
            "errorMessage": None,
            "importedPrintJobCount": 0,
            "skippedExistingCount": 0,
            "skippedOtherInstanceCount": 0,
        }
        if self._copyDatabaseLock.acquire(blocking=False) == False:
            result["errorMessage"] = "Another import or copy is still running."
            return result
        try:
            result.update(importJobs(), success=True)
            self._logger.info("Import done: %s", result)
        except ImportRefusedError as e:
            result["errorMessage"] = e.reason
            self._logger.warning("Import refused: %s", e)
        except Exception:
            result["errorMessage"] = (
                "The import failed, nothing was changed. See octoprint.log for details."
            )
            self._logger.exception("Import failed")
        finally:
            self._copyDatabaseLock.release()
        return result

    @staticmethod
    def _jobsFromRows(rows):
        """Print jobs from the rows of each table, as dicts by field name."""
        jobs = {}
        for jobRow in rows[PrintJobModel]:
            jobs[jobRow["databaseId"]] = (
                jobRow,
                {FilamentModel: [], TemperatureModel: [], CostModel: []},
            )
        for model in (FilamentModel, TemperatureModel, CostModel):
            for row in rows[model]:
                if row["printJob"] in jobs:
                    jobs[row["printJob"]][1][model].append(row)
        return list(jobs.values())

    def _writeImport(self, jobs, mode, onProgress=None):
        """Write print jobs into the database in use, all of them or none.

        Replace deletes the print jobs that are there. An external database may be shared:
        there only the jobs of this instance are deleted, and only its own are taken from
        the file. Append leaves out the jobs that are there already. A print job without
        an instance name counts as one of this instance.

        The connection is not bound to the models: requests running meanwhile keep using
        their own.

        Returns:
            The counts for the result of _runImport().
        """
        jobCount = len(jobs)
        if jobCount == 0:
            raise ImportRefusedError("The file holds no print jobs.")
        for job, _ in jobs:
            if StringUtils.isEmpty(job["instanceName"]):
                job["instanceName"] = self._instanceName

        replace = mode == SettingsKeys.KEY_IMPORTCSV_MODE_REPLACE
        if replace and self._databaseSettings.useExternal:
            if StringUtils.isEmpty(self._instanceName):
                raise ImportRefusedError("This OctoPrint instance has no name.")
            jobs = [job for job in jobs if job[0]["instanceName"] == self._instanceName]
            if len(jobs) == 0:
                raise ImportRefusedError(
                    "The file holds no print jobs of this OctoPrint instance. Nothing "
                    "was changed."
                )

        database = self._buildDatabaseConnection(pooled=False)

        def write():
            self._requireCurrentScheme(database)
            if replace:
                self._deleteReplacedPrintJobs(database)
                newJobs = self._withoutRepetitions(jobs)
            else:
                newJobs = self._withoutRepetitions(self._missingJobs(database, jobs))
            self._insertPrintJobsWithRows(database, newJobs, onProgress)
            return newJobs

        with database.connection_context():
            newJobs = self._runTransaction(database, write)
        return {
            "importedPrintJobCount": len(newJobs),
            "skippedExistingCount": len(jobs) - len(newJobs),
            "skippedOtherInstanceCount": jobCount - len(jobs),
        }

    @staticmethod
    def _requireCurrentScheme(database):
        rows = (
            PluginMetaDataModel.select(PluginMetaDataModel.value)
            .where(
                PluginMetaDataModel.key == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
            )
            .tuples()
            .execute(database)
        )
        for (schemeVersion,) in rows:
            if str(schemeVersion) != str(CURRENT_DATABASE_SCHEME_VERSION):
                raise ImportRefusedError(
                    "The database in use has scheme version "
                    + str(schemeVersion)
                    + ", but this plugin needs version "
                    + str(CURRENT_DATABASE_SCHEME_VERSION)
                    + ". Upgrade the database first."
                )

    def _deleteReplacedPrintJobs(self, database):
        if self._databaseSettings.useExternal == False:
            # Rows whose job is long gone as well, SQLite uses its id again.
            for model in (FilamentModel, TemperatureModel, CostModel, PrintJobModel):
                model.delete().execute(database)
            return
        self._deletePrintJobsWithRows(database, self._deletablePrintJobIds(database))

    def _missingJobs(self, database, jobs):
        """The print jobs that are not in the database yet."""
        present = {
            (self._instanceName if StringUtils.isEmpty(name) else name, fileName, start)
            for name, fileName, start in self._readJobIdentities(database)
        }
        presentMinutes = {
            (name, fileName, start.replace(second=0))
            for name, fileName, start in present
            if isinstance(start, datetime.datetime)
        }

        def isPresent(job):
            # With zero seconds the file may only hold the minute.
            identity = (
                job["instanceName"],
                job["fileName"],
                self._withoutFraction(job["printStartDateTime"]),
            )
            return self._isJobAmong(present, job) or identity in presentMinutes

        return [job for job in jobs if not isPresent(job[0])]

    @staticmethod
    def _withoutRepetitions(jobs):
        """Each print job once.

        More than what tells the jobs in a database apart is compared: two prints within
        a minute look alike in a file that only holds minutes.
        """
        jobsByValues = {}
        for job in jobs:
            values = tuple(
                job[0][name]
                for name in (
                    "instanceName",
                    "fileName",
                    "printStartDateTime",
                    "printEndDateTime",
                    "duration",
                    "printStatusResult",
                )
            )
            jobsByValues.setdefault(values, job)
        return list(jobsByValues.values())

    def _insertPrintJobsWithRows(self, database, jobs, onProgress):
        """Insert print jobs with their rows under new ids."""
        rowsByModel = {FilamentModel: [], TemperatureModel: [], CostModel: []}
        for number, (job, jobRows) in enumerate(jobs, 1):
            if onProgress is not None:
                onProgress(number)
            job.pop("databaseId", None)
            self._sanitizeRowForStrictDatabase(PrintJobModel, job)
            databaseId = PrintJobModel.insert(job).execute(database)
            for model, rows in jobRows.items():
                for row in rows:
                    row.pop("databaseId", None)
                    row["printJob"] = databaseId
                    self._sanitizeRowForStrictDatabase(model, row)
                    rowsByModel[model].append(row)
        for model, rows in rowsByModel.items():
            for batch in chunked(rows, IMPORT_BATCH_SIZE):
                model.insert_many(batch).execute(database)

    def _importSQLiteFile(self, uploadedFilePath, mode):
        if self._databaseSettings.useExternal:
            raise ImportRefusedError(
                "A database file can only be imported into the local database."
            )
        with tempfile.TemporaryDirectory() as folder:
            filePath = os.path.join(folder, "import.db")
            shutil.copyfile(uploadedFilePath, filePath)
            schemeVersion = self._readUploadedSchemeVersion(filePath)
            if mode != SettingsKeys.KEY_IMPORTCSV_MODE_REPLACE:
                if schemeVersion != CURRENT_DATABASE_SCHEME_VERSION:
                    raise ImportRefusedError(
                        "The file has database scheme version "
                        + str(schemeVersion)
                        + ", but Append needs version "
                        + str(CURRENT_DATABASE_SCHEME_VERSION)
                        + ". Replace upgrades older files."
                    )
                return self._writeImport(self._readJobsFromFile(filePath), mode)

            jobCount = self._makeFileCurrent(filePath, schemeVersion)
            self._copySQLiteFile(filePath, self._databaseFileLocation)
            self._schemeUpgradeNeeded = False
            return {"importedPrintJobCount": jobCount}

    @staticmethod
    def _readUploadedSchemeVersion(filePath):
        """Check that a file is a sound database of this plugin and return its scheme
        version."""
        schemeVersion = None
        tables = {}
        try:
            with closing(sqlite3.connect(filePath)) as connection:
                # A file may come from a server that keeps a separate journal.
                connection.execute("PRAGMA journal_mode = DELETE").fetchone()
                if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise sqlite3.DatabaseError("quick_check failed")
                for model in MODELS:
                    table = model._meta.table_name
                    columns = connection.execute(
                        "SELECT name FROM pragma_table_info(?)", (table,)
                    )
                    tables[model] = {name for (name,) in columns}
                if tables[PluginMetaDataModel] and tables[PrintJobModel]:
                    row = connection.execute(
                        "SELECT value FROM pjh_pluginmetadatamodel WHERE key = ?",
                        (PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION,),
                    ).fetchone()
                    if row and re.fullmatch(r"[1-9]\d*", str(row[0]).strip(), re.ASCII):
                        schemeVersion = int(row[0])
        except sqlite3.DatabaseError as e:
            raise ImportRefusedError(
                "The file is no SQLite database, or it is damaged."
            ) from e

        if schemeVersion is not None and schemeVersion > CURRENT_DATABASE_SCHEME_VERSION:
            raise ImportRefusedError(
                "The file has database scheme version "
                + str(schemeVersion)
                + ", but this plugin only knows version "
                + str(CURRENT_DATABASE_SCHEME_VERSION)
                + ". Update the plugin first."
            )
        if schemeVersion is None or (
            schemeVersion == CURRENT_DATABASE_SCHEME_VERSION
            and not all(set(m._meta.columns) <= tables[m] for m in MODELS)
        ):
            raise ImportRefusedError(
                "The file is no database of PrintJobHistoryExtended."
            )
        return schemeVersion

    def _makeFileCurrent(self, filePath, schemeVersion):
        """Upgrade the scheme of a database file and give its nameless print jobs the name
        of this instance.

        Returns:
            The number of print jobs in the file.
        """
        database = SqliteDatabase(filePath)
        databaseSettings = DatabaseManager.DatabaseSettings()
        databaseSettings.fileLocation = filePath
        try:
            self._migrate(database, databaseSettings, schemeVersion)
            PrintJobModel.update(instanceName=self._instanceName).where(
                PrintJobModel.instanceName.is_null() | (PrintJobModel.instanceName == "")
            ).execute(database)
            return PrintJobModel.select().count(database)
        finally:
            database.close()

    def _readJobsFromFile(self, filePath):
        database = SqliteDatabase(filePath)
        with database.connection_context():
            return self._jobsFromRows(
                {
                    model: list(model.select().dicts().execute(database))
                    for model in (
                        PrintJobModel,
                        FilamentModel,
                        TemperatureModel,
                        CostModel,
                    )
                }
            )

    def insertPrintJob(self, printJobModel, patience=0):
        """Insert a new print job with its filament, costs and temperatures.

        Args:
            printJobModel: The print job, not stored yet.
            patience: Seconds to go on trying while the database server is gone.

        Returns:
            Id of the print job, None if it could not be stored or nobody can tell.
        """
        # Identify the originating instance, so a shared database stays attributable.
        if StringUtils.isEmpty(printJobModel.instanceName) == True:
            printJobModel.instanceName = self._instanceName
        try:
            self._savePrintJob(printJobModel, withTemperatures=True, patience=patience)
        except Exception as e:
            self._logger.exception("Could not insert printJob into database:" + str(e))
            if isinstance(e, _OutcomeUnknownError):
                message = (
                    "The connection to the database broke while the printjob was stored. "
                    "It may be there already: reload the table before you store it again."
                )
            else:
                message = (
                    "Could not insert the printjob into the database. See OctoPrint.log "
                    "for details!"
                )
            self.sendErrorMessageToClient("PJH-DatabaseManager", message)
            return None
        return printJobModel.get_id()

    def _savePrintJob(self, printJobModel, withTemperatures, patience=0):
        """Save a print job with its filaments and costs, all of them or nothing.

        Raises:
            _PrintJobGoneError: The print job to change was deleted meanwhile.
            _OutcomeUnknownError: It is stored or not, nobody can tell.
        """
        giveUpAt = time.monotonic() + patience
        isNew = printJobModel.databaseId is None
        # A new print job may go to a database selected meanwhile, a stored one may not.
        token = None if isNew else self._databaseToken

        def readRows():
            rows = [*printJobModel.getFilamentModels()]
            if withTemperatures == True:
                rows.extend(printJobModel.getTemperatureModels())
            if printJobModel.getCosts() != None:
                rows.append(printJobModel.getCosts())
            if self._schemeUpgradeNeeded:
                # Up to scheme 12 the column takes no empty value. The print job counts
                # more than a row that only says there is no temperature.
                rows = [
                    row
                    for row in rows
                    if not isinstance(row, TemperatureModel)
                    or row.sensorValue is not None
                ]
            return rows

        rows = self._executeWithRetry(readRows, "savePrintJob", patience, token)
        for model in (printJobModel, *rows):
            self._sanitizeRowForStrictDatabase(model, model.__data__)
        # Found out once: a lost attempt leaves its ids behind.
        new = [model for model in (printJobModel, *rows) if model.databaseId is None]
        isEverythingSent = False
        isOutcomeUnknown = False

        def save(database):
            nonlocal isEverythingSent
            isEverythingSent = False
            # With the id from an attempt that was rolled back, _saveRow() would update a
            # row that does not exist.
            for model in new:
                model.databaseId = None
            self._saveRow(database, printJobModel)
            # Asked after the UPDATE: from then on nobody else can delete the row. What
            # the UPDATE counts does not tell, MySQL leaves out rows that stay the same.
            if not isNew and not PrintJobModel.select().where(
                PrintJobModel.databaseId == printJobModel.databaseId
            ).exists(database):
                raise _PrintJobGoneError()
            for row in rows:
                row.printJob = printJobModel
                self._saveRow(database, row)
            isEverythingSent = True

        def saveUnlessStored():
            nonlocal isOutcomeUnknown
            # The same one for all rows, whatever is selected in the settings meanwhile.
            database = self._database
            if self._wasStored(database, printJobModel, new):
                return
            if new:
                # _wasStored() has looked. Without a new row it cannot tell.
                isOutcomeUnknown = False
            try:
                self._runTransaction(database, lambda: save(database))
            except Exception as e:
                # What is left after the last row is the COMMIT.
                if isEverythingSent and self._isLostConnection(e):
                    isOutcomeUnknown = True
                raise

        try:
            self._executeWithRetry(
                saveUnlessStored, "savePrintJob", giveUpAt - time.monotonic(), token
            )
        except Exception as e:
            if isOutcomeUnknown:
                raise _OutcomeUnknownError(str(e)) from e
            raise

    @staticmethod
    def _saveRow(database, row):
        """Insert a row, or update it if it has an id.

        Unlike row.save() it names the database: the models are bound to the one in use,
        and that can change between two rows.
        """
        model = type(row)
        values = dict(row.__data__)
        databaseId = values.pop("databaseId", None)
        if databaseId is None:
            row.databaseId = model.insert(values).execute(database)
        else:
            model.update(values).where(model.databaseId == databaseId).execute(database)

    @staticmethod
    def _wasStored(database, printJobModel, new):
        """Whether the attempt before has stored the print job although it failed.

        The connection can break after the server committed and before its answer
        arrives. The last new row tells: it is there or nothing is.

        Args:
            database: Where to look, the one that is written to next.
            printJobModel: The print job to save.
            new: The models that had no id before the first attempt, in saving order.
        """
        if not new or new[-1].databaseId is None:
            return False
        # Ids can be given out again after a server restart, so an id alone is no proof.
        # No date is compared, MySQL cuts the microseconds off.
        if new[0] is printJobModel:
            return (
                PrintJobModel.select()
                .where(
                    PrintJobModel.databaseId == printJobModel.databaseId,
                    PrintJobModel.instanceName == printJobModel.instanceName,
                    PrintJobModel.fileName == printJobModel.fileName,
                )
                .exists(database)
            )
        model = type(new[-1])
        return (
            model.select()
            .where(
                model.databaseId == new[-1].databaseId,
                model.printJob == printJobModel.databaseId,
            )
            .exists(database)
        )

    def updatePrintJob(self, printJobModel, rollbackHandler=None, withTemperatures=False):
        """Update a print job, optionally with its temperatures.

        Args:
            printJobModel: The changed print job.
            rollbackHandler: Called if the print job could not be stored.
            withTemperatures: Store the temperatures as well.

        Returns:
            True if the print job was stored.
        """
        try:
            # Temperatures only for the edit dialog: it is the one caller that changes
            # them. Leaving them out there silently dropped every temperature edit.
            self._savePrintJob(printJobModel, withTemperatures)
        except Exception as e:
            if isinstance(e, _PrintJobGoneError):
                self._logger.warning(
                    "Could not update printJob '%s', it was deleted meanwhile",
                    printJobModel.databaseId,
                )
                message = "PrintJob not in database anymore!"
            else:
                self._logger.exception(
                    "Could not update printJob into database:" + str(e)
                )
                if isinstance(e, _OutcomeUnknownError):
                    message = (
                        "The connection to the database broke while the printjob ('"
                        + str(printJobModel.fileName)
                        + "') was changed. Reload the table to see whether the change "
                        "was stored."
                    )
                else:
                    message = (
                        "Could not update the printjob ('"
                        + str(printJobModel.fileName)
                        + "') into the database. See OctoPrint.log for details!"
                    )
            # The parameter is optional, so calling it unconditionally would raise a
            # TypeError that hides the actual database error.
            if rollbackHandler != None:
                rollbackHandler()
            self.sendErrorMessageToClient("PJH-DatabaseManager", message)
            return False
        return True

    #
    def calculatePrintJobsStatisticByQuery(self, tableQuery):
        """Return the statistics of the print jobs matching the table query."""
        # The scope nests with the one inside loadPrintJobsByQuery below - that is exactly
        # the case _connectionScope's depth counter exists for: the inner scope must not
        # hand the connection back while this method is still walking the results.
        return self._read(
            lambda: self._calculatePrintJobsStatisticByQuery(tableQuery),
            "calculatePrintJobsStatisticByQuery",
        )

    def _calculatePrintJobsStatisticByQuery(self, tableQuery):

        printJobCount = 0
        duration = 0
        length = 0.0
        weight = 0.0
        fileSize = 0
        statusDict = dict()
        materialDict = dict()
        spoolDict = dict()
        firstDate = None
        lastDate = None
        newTableQuery = tableQuery.copy()
        newTableQuery["sortColumn"] = "printStartDateTime"
        newTableQuery["sortOrder"] = "asc"
        newTableQuery["from"] = 0
        newTableQuery["to"] = 999999
        allJobModels = self.loadPrintJobsByQuery(newTableQuery)

        for job in allJobModels:
            printJobCount = printJobCount + 1
            if firstDate == None:
                firstDate = job.printStartDateTime
            if job.printEndDateTime != None:
                lastDate = job.printEndDateTime
            tempJobFileSize = job.fileSize
            if tempJobFileSize == None:
                tempJobFileSize = 0
            fileSize = fileSize + tempJobFileSize
            # An empty text in SQLite counts as no duration as well.
            duration = duration + (job.duration or 0)
            statusResult = job.printStatusResult

            if statusResult in statusDict:
                currentCount = statusDict[statusResult]
                currentCount = currentCount + 1
                statusDict[statusResult] = currentCount
            else:
                statusDict[statusResult] = 1

            allFilaments = job.getFilamentModels()
            if allFilaments != None:
                for filla in filamentsForStatistic(allFilaments):
                    if StringUtils.isEmpty(filla.usedLength) == False:
                        length = length + filla.usedLength
                    if StringUtils.isEmpty(filla.usedWeight) == False:
                        weight = weight + filla.usedWeight

                    if StringUtils.isEmpty(filla.spoolName) == False:
                        # spoolsSet.add(filla.spoolName)
                        if filla.spoolName in spoolDict:
                            currentCount = spoolDict[filla.spoolName]
                            currentCount = currentCount + 1
                            spoolDict[filla.spoolName] = currentCount
                        else:
                            spoolDict[filla.spoolName] = 1

                    if StringUtils.isEmpty(filla.material) == False:
                        # materialsSet.add(filla.material)
                        if filla.material in materialDict:
                            currentCount = materialDict[filla.material]
                            currentCount = currentCount + 1
                            materialDict[filla.material] = currentCount
                        else:
                            materialDict[filla.material] = 1

        # do formatting
        queryString = self._buildQueryString(tableQuery)
        # No jobs in the query, or none with a date, leave the range empty.
        firstDateString = ""
        if firstDate != None:
            firstDateString = firstDate.strftime("%d.%m.%Y %H:%M")
        lastDateString = ""
        if lastDate != None:
            lastDateString = lastDate.strftime("%d.%m.%Y %H:%M")
        fromToString = ""
        if firstDateString != "" or lastDateString != "":
            fromToString = firstDateString + " - " + lastDateString
        durationString = StringUtils.secondsToText(duration)
        lengthString = self._buildLengthString(length)
        weightString = self._buildWeightString(weight)
        statusString = self._buildStatusString(statusDict)
        materialString = self._buildDictlString(materialDict)
        spoolString = self._buildDictlString(spoolDict)
        fileSizeString = StringUtils.get_formatted_size(fileSize)
        return {
            "printJobCount": printJobCount,
            "query": queryString,
            "fromToDate": fromToString,
            "duration": durationString,
            "usedLength": lengthString,
            "usedWeight": weightString,
            "fileSize": fileSizeString,
            "printStatus": statusString,
            "material": materialString,
            "spools": spoolString,
        }

    def _buildLengthString(self, length):
        lengthString = StringUtils.formatFloatSave(
            "{:.02f}", TransformPrintJob2JSON.convertMM2M(length), "-"
        )
        if lengthString != "-":
            lengthString = lengthString + "m"
        return lengthString

    def _buildWeightString(self, weight):
        weightString = StringUtils.formatFloatSave("{:.02f}", weight, "-")
        if weightString != "-":
            weightString = weightString + "g"
        return weightString

    def _buildQueryString(self, tableQuery):
        result = ""
        if "startDate" in tableQuery:
            startDate = tableQuery["startDate"]
            endDate = tableQuery["endDate"]
            if len(startDate) > 0 and len(endDate) > 0:
                # EndDay + 1
                # startDateTime = datetime.datetime.strptime(startDate, "%d.%m.%Y")
                # endDateTime = datetime.datetime.strptime(endDate, "%d.%m.%Y") +
                #     datetime.timedelta(days=1)
                result = "Timeframe: " + startDate + " - " + endDate + ","

        if len(result) == 0:
            result = "Timeframe: all,"

        if tableQuery["filterName"] == "onlySuccess":
            result = result + " Filter: only successful"
        if tableQuery["filterName"] == "onlyFailed":
            result = result + " Filter: only failed"
        if tableQuery["filterName"] == "all":
            result = result + " Filter: all"

        return result

    def _buildStatusString(self, statusDict):
        result = ""
        if "success" in statusDict:
            result = "success(" + str(statusDict["success"]) + ")"
        if "canceled" in statusDict:
            if len(result) != 0:
                result += ", "
            result = result + "canceled(" + str(statusDict["canceled"]) + ")"
        if "failed" in statusDict:
            if len(result) != 0:
                result += ", "
            result = result + "failed(" + str(statusDict["failed"]) + ")"

        return result

    def _buildDictlString(self, myDict):
        result = ""

        keys = myDict.keys()
        for key in keys:
            count = myDict[key]
            if len(result) != 0:
                result = result + ", "
            result = result + key + "(" + str(count) + ")"

        if len(result) == 0:
            result = "-"
        return result

    def countPrintJobsByQuery(self, tableQuery):
        """Return the number of print jobs matching the table query."""

        # filterName = tableQuery["filterName"]

        myQuery = PrintJobModel.select()
        myQuery = self._addTableQueryToSelect(myQuery, tableQuery)
        # self._addTableQueryToSelect(myQuery, tableQuery)
        # if (filterName == "onlySuccess"):
        # 	myQuery = myQuery.where(PrintJobModel.printStatusResult == "success")
        # elif (filterName == "onlyFailed"):
        # 	myQuery = myQuery.where(PrintJobModel.printStatusResult != "success")

        return self._read(lambda: myQuery.count(), "countPrintJobsByQuery")

    def loadPrintJobsByQuery(self, tableQuery):
        """Return one page of print jobs matching the table query."""
        offset = int(tableQuery["from"])
        limit = int(tableQuery["to"])
        # sortColumn = tableQuery["sortColumn"]
        # sortOrder = tableQuery["sortOrder"]
        # filterName = tableQuery["filterName"]

        # dont use join "Kartesischs-Produkt" myQuery =
        # PrintJobModel.select().join(FilamentModel).offset(offset).limit(limit)
        myQuery = PrintJobModel.select().offset(offset).limit(limit)
        myQuery = self._addTableQueryToSelect(myQuery, tableQuery)
        # if (filterName == "onlySuccess"):
        # 	myQuery = myQuery.where(PrintJobModel.printStatusResult == "success")
        # elif (filterName == "onlyFailed"):
        # 	myQuery = myQuery.where(PrintJobModel.printStatusResult != "success")
        #
        # if ("printStartDateTime" == sortColumn):
        # 	if ("desc" == sortOrder):
        # 		myQuery = myQuery.order_by(PrintJobModel.printStartDateTime.desc())
        # 	else:
        # 		myQuery = myQuery.order_by(PrintJobModel.printStartDateTime)
        # if ("fileName" == sortColumn):
        # 	if ("desc" == sortOrder):
        # 		myQuery = myQuery.order_by(PrintJobModel.fileName.desc())
        # 	else:
        # 		myQuery = myQuery.order_by(PrintJobModel.fileName)
        # if ("startDate" in tableQuery):
        # 	startDate = tableQuery["startDate"]
        # 	endDate = tableQuery["endDate"]
        # 	if (len(startDate) > 0 and len(endDate) > 0):
        # 		# EndDay + 1
        # 		startDateTime = datetime.datetime.strptime(startDate, "%d.%m.%Y")
        # 		endDateTime = datetime.datetime.strptime(endDate, "%d.%m.%Y") +
        # 		    datetime.timedelta(days=1)
        #
        # 		# myQuery = myQuery.where( (( PrintJobModel.printStartDateTime ==
        # 		    startDate) | ( PrintJobModel.printStartDateTime >  startDate))
        # 		# 						 &
        # 		# 						 ((PrintJobModel.printStartDateTime == endDate) |
        # 		    ( PrintJobModel.printStartDateTime <  startDate)) )
        # 		myQuery = myQuery.where( ( ( PrintJobModel.printStartDateTime >
        # 		    startDateTime) & ( PrintJobModel.printStartDateTime < endDateTime))
        # 								 )

        return self._read(
            lambda: self._materializePrintJobs(myQuery, "loadPrintJobsByQuery"),
            "loadPrintJobsByQuery",
        )

    def _addTableQueryToSelect(self, myQuery, tableQuery):

        sortColumn = tableQuery["sortColumn"]
        sortOrder = tableQuery["sortOrder"]
        filterName = tableQuery["filterName"]

        # - status
        if filterName == "onlySuccess":
            myQuery = myQuery.where(PrintJobModel.printStatusResult == "success")
        elif filterName == "onlyFailed":
            myQuery = myQuery.where(PrintJobModel.printStatusResult != "success")
        # -sorting
        if "printStartDateTime" == sortColumn:
            if "desc" == sortOrder:
                myQuery = myQuery.order_by(PrintJobModel.printStartDateTime.desc())
            else:
                myQuery = myQuery.order_by(PrintJobModel.printStartDateTime)
        if "fileName" == sortColumn:
            if "desc" == sortOrder:
                myQuery = myQuery.order_by(fn.Lower(PrintJobModel.fileName).desc())
            else:
                myQuery = myQuery.order_by(fn.Lower(PrintJobModel.fileName))
        # - date range
        if "startDate" in tableQuery:
            startDate = tableQuery["startDate"]
            endDate = tableQuery["endDate"]
            if len(startDate) > 0 and len(endDate) > 0:
                # EndDay + 1
                startDateTime = datetime.datetime.strptime(startDate, "%d.%m.%Y")
                endDateTime = datetime.datetime.strptime(
                    endDate, "%d.%m.%Y"
                ) + datetime.timedelta(days=1)

                # myQuery = myQuery.where( (( PrintJobModel.printStartDateTime ==
                #     startDate) | ( PrintJobModel.printStartDateTime >  startDate))
                # 						 &
                # 						 ((PrintJobModel.printStartDateTime == endDate) |
                # 						     ( PrintJobModel.printStartDateTime <
                # 						     startDate)) )
                myQuery = myQuery.where(
                    (PrintJobModel.printStartDateTime >= startDateTime)
                    & (PrintJobModel.printStartDateTime < endDateTime)
                )
        # - search query (only filename)
        if "searchQuery" in tableQuery:
            searchQueryValue = tableQuery["searchQuery"]
            if len(searchQueryValue) > 0:
                myQuery = myQuery.where(PrintJobModel.fileName.contains(searchQueryValue))
                pass
        # - instance (only relevant when several OctoPrint instances share one database).
        #   Absent or "all" means: show everything.
        if "instanceName" in tableQuery:
            instanceNameValue = tableQuery["instanceName"]
            if (
                StringUtils.isEmpty(instanceNameValue) == False
                and instanceNameValue != "all"
            ):
                myQuery = myQuery.where(PrintJobModel.instanceName == instanceNameValue)
                pass
        return myQuery

    def loadCalendarJobs(self, startDay, endDay, instanceName):
        """Jobs started from startDay to endDay (both included) and their filament in
        grams.

        Only the columns the calendar shows, in two queries: the full models would pull
        filaments, temperatures and costs with three more queries per job.
        """
        start, end = PrintCalendar.dayRange(startDay, endDay)

        def inRange(query):
            query = query.where(
                (PrintJobModel.printStartDateTime >= start)
                & (PrintJobModel.printStartDateTime < end)
            )
            if StringUtils.isEmpty(instanceName) == False and instanceName != "all":
                query = query.where(PrintJobModel.instanceName == instanceName)
            return query

        def doLoad():
            jobs = list(
                inRange(
                    PrintJobModel.select(
                        PrintJobModel.databaseId,
                        PrintJobModel.fileName,
                        PrintJobModel.printStartDateTime,
                        PrintJobModel.printEndDateTime,
                        PrintJobModel.duration,
                        PrintJobModel.printStatusResult,
                        PrintJobModel.instanceName,
                    )
                ).order_by(PrintJobModel.printStartDateTime, PrintJobModel.databaseId)
            )
            filamentsByJob = {}
            filaments = inRange(
                FilamentModel.select(
                    FilamentModel.printJob, FilamentModel.toolId, FilamentModel.usedWeight
                ).join(PrintJobModel)
            )
            for filla in filaments:
                filamentsByJob.setdefault(filla.printJob_id, []).append(filla)
            weights = {}
            for jobId, fillas in filamentsByJob.items():
                weight = 0.0
                for filla in filamentsForStatistic(fillas):
                    # SQLite keeps whatever was imported, an empty string included
                    if isinstance(filla.usedWeight, (int, float)):
                        weight += filla.usedWeight
                weights[jobId] = weight
            return jobs, weights

        return self._read(doLoad, "loadCalendarJobs")

    def loadKnownInstanceNames(self):
        """Distinct instance names present in the database, for the filter UI."""

        def doLoad():
            allNames = []
            for job in PrintJobModel.select(PrintJobModel.instanceName).distinct():
                if StringUtils.isEmpty(job.instanceName) == False:
                    allNames.append(job.instanceName)
            return sorted(allNames)

        return self._read(doLoad, "loadKnownInstanceNames")

    def loadSelectedPrintJobs(self, selectedDatabaseIds):
        """Return the print jobs with the given comma-separated ids."""
        selectedDatabaseIdsSplitted = selectedDatabaseIds.split(",")
        databaseArray = []

        for dbId in selectedDatabaseIdsSplitted:
            databaseArray.append(dbId)

        myQuery = (
            PrintJobModel.select()
            .where(PrintJobModel.databaseId << databaseArray)
            .order_by(PrintJobModel.printStartDateTime.desc())
        )
        return self._read(
            lambda: self._materializePrintJobs(myQuery, "loadSelectedPrintJobs"),
            "loadSelectedPrintJobs",
        )

    def loadAllPrintJobs(self):
        """Return all print jobs, newest first."""
        myQuery = PrintJobModel.select().order_by(PrintJobModel.printStartDateTime.desc())
        return self._read(
            lambda: self._materializePrintJobs(myQuery, "loadAllPrintJobs"),
            "loadAllPrintJobs",
        )

        # return PrintJobModel.select().offset(offset).limit(limit).order_by(
        #     PrintJobModel.printStartDateTime.desc()
        # )
        # all = PrintJobModel.select().join(FilamentModel).switch(PrintJobModel).join(
        #     TemperatureModel
        # ).order_by(PrintJobModel.printStartDateTime.desc())
        # allDict = all.dicts()
        # result = prefetch(allJobsQuery, FilamentModel)
        # return result
        # return allDict

    def loadPrintJob(self, databaseId):
        """Return a print job by id with all its rows, or None if the id is invalid or
        unknown."""
        databaseIdAsInt = StringUtils.transformToIntOrNone(databaseId)
        if databaseIdAsInt == None:
            self._logger.error(
                "Could not load PrintJob, because not a valid databaseId '"
                + str(databaseId)
                + "' maybe not a number"
            )
            return None
        query = PrintJobModel.select().where(PrintJobModel.databaseId == databaseIdAsInt)
        printJobs = self._read(
            lambda: self._materializePrintJobs(query, "loadPrintJob"), "loadPrintJob"
        )
        return printJobs[0] if printJobs else None

    def movePrintJobFiles(
        self,
        sourceOrigin,
        sourcePath,
        destinationOrigin,
        destinationPath,
        isFolder=False,
    ):
        """Let the print jobs of this instance follow a file or folder that was moved.

        Only where the file is changes. The file name stays: it is the one that was
        printed, and it can be edited.

        Args:
            sourceOrigin: Storage it was in, e.g. ``local``.
            sourcePath: Its path in there.
            destinationOrigin: Storage it is in now.
            destinationPath: Its path in there.
            isFolder: The paths are those of a folder, which was moved with its content.

        Returns:
            The number of print jobs changed, None if that failed.
        """

        def isOwn(instanceName):
            # Every instance has files of its own. In a shared database a job without a
            # name may belong to any of them.
            if StringUtils.isEmpty(instanceName):
                return self._databaseSettings.useExternal == False
            return instanceName == self._instanceName

        def isMoved(filePath):
            if isFolder:
                return filePath.startswith(sourcePath + "/")
            return filePath == sourcePath

        filePathName = PrintJobModel.filePathName
        candidates = PrintJobModel.select(
            PrintJobModel.databaseId,
            PrintJobModel.instanceName,
            PrintJobModel.fileOrigin,
            filePathName,
        ).where(
            filePathName.startswith(sourcePath + "/")
            if isFolder
            else filePathName == sourcePath
        )

        def move(database):
            movedCount = 0
            # Compared here as well: a database may not tell upper from lower case.
            for databaseId, instanceName, origin, filePath in list(
                candidates.tuples().execute(database)
            ):
                if (
                    not isOwn(instanceName)
                    or fileOriginOrLocal(origin) != sourceOrigin
                    or not isMoved(filePath)
                ):
                    continue
                values = {"filePathName": destinationPath + filePath[len(sourcePath) :]}
                if destinationOrigin != sourceOrigin:
                    values["fileOrigin"] = destinationOrigin
                PrintJobModel.update(values).where(
                    PrintJobModel.databaseId == databaseId
                ).execute(database)
                movedCount += 1
            return movedCount

        def moveInTransaction():
            database = self._database
            return self._runTransaction(database, lambda: move(database))

        try:
            return self._executeWithRetry(moveInTransaction, "movePrintJobFiles")
        except Exception as e:
            self._logger.exception(
                "Could not change the file of the print jobs from '%s' to '%s': %s",
                sourcePath,
                destinationPath,
                e,
            )
            self.sendErrorMessageToClient(
                "PJH-DatabaseManager",
                "'"
                + str(sourcePath)
                + "' was moved, but its print jobs still have the old path. See "
                "OctoPrint.log for details!",
            )
            return None

    def deletePrintJob(self, databaseId):
        """Delete a print job with its related rows.

        Args:
            databaseId: Id of the print job.

        Returns:
            True if the print job is not in the database anymore.
        """
        databaseIdAsInt = StringUtils.transformToIntOrNone(databaseId)
        if databaseIdAsInt == None:
            self._logger.error(
                "Could not delete PrintJob, because not a valid databaseId '"
                + str(databaseId)
                + "' maybe not a number"
            )
            return False

        def delete():
            database = self._database
            self._runTransaction(
                database,
                lambda: self._deletePrintJobsWithRows(database, [databaseIdAsInt]),
            )

        try:
            self._executeWithRetry(delete, "deletePrintJob", token=self._databaseToken)
        except Exception as e:
            self._logger.exception("Could not delete printJob from database:" + str(e))
            self.sendErrorMessageToClient(
                "PJH-DatabaseManager",
                "Could not delete the printjob ('"
                + str(databaseId)
                + "') from the database. See OctoPrint.log for details!",
            )
            return False
        return True
