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
| Plug channel (idx) | empty | relay channel, `1` for a single-relay plug |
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
| Read temperature from printer after print start with a delay of | 60 s | the bed and tool temperatures are read once, after the printer has heated up |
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

- **Export** downloads all print jobs as a CSV file.
- **Import** uploads a CSV file and either **appends** it (default) or **replaces** the
  current database. A backup of the database is created before every import; spools in
  Spool Manager Extended are not changed.

The delimiter is a comma, a header row is required and the column order doesn't matter.
Mandatory columns are `Print result [success canceled failed]`, `File Name`,
`Start Datetime [yyyy-mm-dd hh:mm]` and `Duration`; columns with other names are skipped.
Dates are written as ISO 8601 (`2026-12-19 14:05`), so spreadsheets read them the same way
in every language. Files from older versions, with `dd.mm.yyyy` dates and the
`[dd.mm.yyyy hh:mm]` headers, can still be imported.
The **sample csv** link downloads a file with every column.

## Storage

![Storage tab of the plugin settings](../assets/img/settings-storage.png)

| Section | What it does |
| --- | --- |
| Migration from Print Job History | opens the [migration dialog](User-Guide.md#migrating-from-printjobhistory) while an old installation is found |
| Instance Name | identifies the jobs of this OctoPrint instance in a shared external database; renaming hides jobs stored under the old name |
| Database Backend | local SQLite3 database (default) or an external database; save the settings before a change takes effect |
| Local SQLite3 Database | location of the database file (delete and download buttons) and of the snapshot images |
| External Database | type (MySQL/MariaDB), host, port, database name, user and password, with a connection test |
| Database scheme | scheme version of each database and its number of print jobs, with an upgrade button when needed |

Snapshot images are always stored as files on this OctoPrint instance, never in the
database, and are not shared with other instances. Backups are named like
`printJobHistoryExtended-backup-V2-20191207-0924.db`.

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
