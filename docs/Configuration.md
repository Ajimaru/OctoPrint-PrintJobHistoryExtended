# Configuration

All settings live in **Settings → Print Job History Extended**, in eight tabs. The header
shows the installed version.

## General

![General tab of the plugin settings](../assets/img/settings-general.png)

### Recording

| Setting | Default | Effect |
| --- | --- | --- |
| Capture print history | only on successful prints | `none`, `always` or `only on successful prints` |
| Ignore prints shorter than | 30 s | acknowledging an error on the printer can look like a print of a few seconds; `0` records every print |
| Show print job edit dialog after print | on, only on successful prints | opens the edit dialog when a print ends: `always`, `only on successful prints` or `only on canceled/failed prints` |

### Filament

Filament usage, spool assignment and material cost come from
[Spool Manager Extended](https://github.com/Ajimaru/OctoPrint-SpoolManagerExtended) (2.0.0+).
The status shows whether it is available. **Don't notify me again** silences the hint when it
is missing.

### Currency and printer running cost

| Setting | Default | Effect |
| --- | --- | --- |
| Currency symbol | `€` | shown with every cost |
| String format | `%v %s` | `%v` is the value, `%s` the symbol |
| Purchase price | empty | what the printer cost, in your currency |
| Expected lifespan | empty | printing hours before the machine is written off |
| Maintenance per hour | empty | spare parts and servicing, spread over one printing hour; with Maintenance Manager Pro Plus part prices, lower it by the parts it tracks, which come as the job's spare parts cost |
| Wear multiplier | 1.0 | scales depreciation and maintenance; raise it for heavy wear, such as abrasive filaments |

The status in this section shows whether
[Maintenance Manager Pro Plus](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus)
is available. It is optional and adds the spare parts cost of each job.

The printer cost of a job is only calculated once purchase price, lifespan and maintenance
are filled in; time spent paused is not charged. If the [CostEstimation](https://plugins.octoprint.org/plugins/costestimation/)
plugin is installed, its cost settings are imported once.

### Electricity

Measured through the [Tasmota](https://plugins.octoprint.org/plugins/tasmota/) plugin; the
status shows whether it is available.

| Setting | Default | Effect |
| --- | --- | --- |
| Printer's smart plug | None | which Tasmota plug powers this printer |
| Plug channel (idx) | empty | relay channel, `1` for a single-relay plug; filled in when you select the plug |
| Price per kWh | empty | electricity price in your currency |
| Don't warn me about the Tasmota polling interval | off | energy is only recorded while Tasmota polls the plug; a 1 minute interval is recommended, otherwise short prints record too few samples |

### Slicer settings and plugin check

| Setting | Default | Effect |
| --- | --- | --- |
| Slicer Settings expressions | `;(.*)=(.*)` and `;   (.*),(.*)` | one regular expression per line to read the slicer settings from the G-code; the first group is the key, the second the value. Files stored on the printer (Moonraker, Bambu Lab) are downloaded once at the start of the print for this; an empty field turns slicer settings off |
| Activate Plugin dependency check | on | shows the [optional plugins](User-Guide.md#optional-plugins) hint when a plugin is missing |

## Camera

![Camera tab of the plugin settings](../assets/img/settings-camera.png)

| Setting | Default | Effect |
| --- | --- | --- |
| Image of the print job | File preview (slicer thumbnail) | `File preview (slicer thumbnail)`, `Webcam snapshot` or `No image` |
| Take the snapshot when the printer sends `M118 //action:pjhTakeSnapshot` | off | webcam only: the G-code picks the moment, such as once the bed has moved to the front; without the command the snapshot is taken at the end of the print. Only printers connected directly (serial) send such commands |

The image is taken when the print ends. If the selected source has no image to give, the
other one is used. The preview is the one the slicer embedded into the print file (G-code,
3MF): OctoPrint reads it from uploaded files, the printer connection provides it for files
stored on the printer (Moonraker, Bambu Lab), and older uploads use the preview a thumbnail
plugin (Slicer Thumbnails, Cura Thumbnails) stored for them.

The webcam snapshot uses the webcam selected for snapshots under *Webcam & Timelapse*, turned
the way it is configured there; without one, the file preview is used.

## Temperature

![Temperature tab of the plugin settings](../assets/img/settings-temperature.png)

| Setting | Default | Effect |
| --- | --- | --- |
| Read temperature from printer after print start with a delay of | 60 s | nothing is recorded before that; from then on the bed and tool temperatures are read every 15 seconds |
| Default extruder tool | `tool0` | the tool whose temperature is recorded |

## Report

![Report tab of the plugin settings](../assets/img/settings-report.png)

Reports are rendered from Jinja templates, one for a single print job and one for several.

- **Print Job - Report Template** shows the template in use; the orange button resets it to
  the default, the blue one downloads it.
- **Upload Print Job - Report** replaces it with your own template.
- **Create Sample-Report** renders the template with sample data, to check a template.

## Export / Import

![Export and import tab of the plugin settings](../assets/img/settings-export-import.png)

The tab works on the **database in use**, named at its top. Another one selected in the
Storage tab counts once the settings are saved. The tab is built the same way in Spool
Manager Extended, Print Job History Extended and Maintenance Manager Pro Plus.

| Export | Content |
| --- | --- |
| CSV file | all print jobs, for a spreadsheet or for the CSV import; from an external database those of all printers |
| Database file (.db) | a complete copy of the local database |
| SQL dump (.sql) | a complete copy of the plugin's tables in the external MySQL / MariaDB database |
| Legacy: Print History | the print jobs of the Print History plugin as a CSV file, while that plugin is installed |

| Import | Takes the print jobs from |
| --- | --- |
| CSV Import | a CSV file |
| Database File Restore (.db) | a copy of the local database; Replace also accepts one of an older version |
| SQL Dump Import (.sql) | an SQL dump of this plugin with the same database scheme version |

- **Append** keeps all print jobs and adds those of the file. Jobs that are already there (same
  instance name, file and start time) are skipped, those of other printers keep their name.
- **Replace** deletes the print jobs first, after a question that names their number. In the
  local database these are all of them. In an external database only the print jobs of this
  printer are replaced, by those of the same name in the file; print jobs of other printers
  stay as they are, and those in the file are left out. Jobs without an instance name count as
  jobs of this printer.
- Before every import, a backup of the database in use is created and downloaded. If that
  fails, nothing is imported.
- If a file has an error, nothing is imported and the print jobs are as before. Errors in a
  CSV file are listed with row and column.
- Replace also deletes the pictures of print jobs that no longer exist. The pictures are saved
  as a zip file in the plugin's data folder before. A picture belongs to the second its print
  started: a CSV file of an older version only has minutes, so its print jobs lose their
  pictures with Replace.
- While the printer is printing or paused, imports are refused. A file may have up to 100 MB.
- Spools in Spool Manager Extended are not changed.

### CSV format

- One header row, then one row per print job; separator comma, encoding UTF-8 (files saved by
  Excel as "CSV UTF-8" work too). Empty rows are skipped.
- The columns may be in any order and unknown ones are skipped. Mandatory are
  `Print result [success canceled failed]`, `Start Datetime [yyyy-mm-dd hh:mm:ss]`,
  `Duration` and `File Name`. The tab lists every column, **Download example CSV** has a value
  in each.
- Numbers have a decimal point, dates are ISO 8601 (`2026-12-19 14:05:30`). Files of older
  versions, without seconds or with `dd.mm.yyyy` dates and headers, can still be imported.
- A duration is written like `1d2h3m4s` or `2h3m`, or as a number of seconds; `-` if it is
  not known.
- An empty cell or a `-` stands for no value.
- Pictures and the filament of each tool are not in a CSV file. The database file and the SQL
  dump hold everything but the pictures.

### File names

| File | Name |
| --- | --- |
| Exports | `PrintJobHistoryExtended-print-jobs-20261227-1430.csv`, `…-database-….db`, `…-sql-dump-….sql` |
| Only the selected jobs | `PrintJobHistoryExtended-print-jobs-selected-….csv` |
| Example and legacy CSV | `PrintJobHistoryExtended-print-jobs-example.csv`, `…-print-history-jobs-….csv` |
| Backup before an import | `PrintJobHistoryExtended-backup-before-import-….db`, `.sql` or `.csv` |
| Backup before a scheme upgrade | `PrintJobHistoryExtended-backup-before-upgrade-V12-….db` or `.sql` |

## Storage

![Storage tab of the plugin settings](../assets/img/settings-storage.png)

| Section | What it does |
| --- | --- |
| Instance Name | names this OctoPrint in the database, so each instance sharing an external database needs its own; existing jobs stay under the old name when it is changed. An empty name is filled with OctoPrint's name or the host name |
| Local SQLite3 Database | default; shows the database file and the folder of the snapshot images, and buttons to test, empty and download the database |
| External Database | MySQL or MariaDB: host, port, database name, user and password; buttons to test it, delete the print jobs of this instance, copy the local print jobs into it and, once it is in use, download an SQL dump of it (all instances). Saving creates missing tables |
| Database scheme | scheme version and number of print jobs of the local and, when selected, the external database, and the scheme version this plugin needs; offers the scheme upgrade of an external database when it is older, which asks before it starts |
| Migration from Print Job History | opens the [migration dialog](User-Guide.md#migrating-from-printjobhistory); only shown while an old installation is found |

The database is selected with the radio button in its section; the change applies when the
settings are saved. With an external database you are responsible for your own backups.

Deleting works on the database it is listed under, whichever one is in use. In an external
database only the print jobs stored under the saved name of this instance and those without an
instance name are deleted. Those of other names stay, also the ones from before a rename. Two
OctoPrints with the same name are one instance to the database: deleting removes the print
jobs of both.

**Test Connection** says why a connection fails, such as a wrong password, an unknown host or
a database that does not exist. What the server answered is in `octoprint.log`.

A print that ends while the database server restarts is not lost: the plugin tries for about
30 seconds to store it. If the server stays away longer, a message in the browser says that the
print job is missing.

Copying needs a successful **Test Connection** first and adds the local print jobs to those
already there; jobs that are already there are skipped. The button stays off, and the tab
says why, while the external database holds print jobs of this instance name: delete them
first to copy again, or give this OctoPrint a different name when they are from another one.
It also stays off when there are no local print jobs or when one of the databases has
another scheme version than this plugin.

Snapshot images are always stored as files on this OctoPrint instance, never in the
database, and are not shared with other instances.

A local database is upgraded to a new scheme at startup, an external one only when you press
**Upgrade database scheme**, as other OctoPrints may share it. Until then a yellow
notification and a line above the print jobs tell everyone who may change the settings about
it, both with a link to this tab. A closed notification comes back with the next page load;
once one instance has done the upgrade, the notice disappears on the others with the next
load of the table.

![Notification and line above the print jobs while the scheme upgrade is pending](../assets/img/scheme-upgrade-notice.png)

Before a scheme upgrade and before an import the local database file is copied in its
folder, named by scheme version, date and time, like
`printJobHistoryExtended-backup-V12-20200812-0924.db`.

## Debugging

![Debugging tab of the plugin settings](../assets/img/settings-debugging.png)

| Setting | Default | Effect |
| --- | --- | --- |
| SQL Logging enabled | off | logs every SQL statement; restart OctoPrint after changing it |

## Info

Links to this wiki and names the original maintainers of the plugin.

## Permissions

The plugin adds three permissions, all granted to the admins and users groups by default
(see OctoPrint's *Access Control*):

| Permission | Allows |
| --- | --- |
| View print job history | the table, statistics, reports, compare and CSV export |
| Edit print jobs | adding and editing jobs, images and notes |
| Delete print jobs | deleting jobs |

Importing CSV files and the database actions in the settings need OctoPrint's settings
permission.
