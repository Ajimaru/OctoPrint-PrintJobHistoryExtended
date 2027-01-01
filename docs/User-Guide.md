# User Guide

Print Job History Extended records every print job (result, duration, temperatures, filament
use, cost, slicer settings and an image) and stores it in a database. Data is collected from
OctoPrint itself and, where available, from other plugins.

The interface follows OctoPrint's language setting; English and German are included.

> [!CAUTION]
> This is a personal project in an early development stage. It has not been fully tested;
> use it at your own risk.

## Requirements

- **OctoPrint 2.0.0 or newer.** The plugin declines to load on a 1.x core.
- **Python 3.9 to 3.15**, the versions OctoPrint 2.x runs on.

## What is recorded

Per print job:

- result (success, failed, canceled), start and end time, and the duration; time spent
  paused, or after cancel was pressed, does not count towards the duration. On a Klipper
  printer (Moonraker) this includes pauses at the printer itself
- bed and tool temperature of one selectable tool
- user, file name and file size; the user is who started the print in OctoPrint, a print
  started at the printer has none until you save its dialog
- a note, written in a rich-text editor
- one image: a webcam snapshot or the slicer preview from the file
- printed layers and height
- spool name, material, used and calculated length, used weight and filament cost
- a cost breakdown: filament, electricity (measured, when a Tasmota plug reports it), printer
  wear and free-form other costs
- the slicer settings, read from the G-code; a file stored on the printer (Moonraker, Bambu
  Lab) is downloaded for this once, 30 seconds after the print started

What is recorded, and when the edit dialog opens afterwards, is set in
[Configuration](Configuration.md#general).

## How a print job is recorded

```mermaid
flowchart TD
    start["Print started"] --> model["New print job<br/>(file, user, start time)"]
    model --> temps["Temperatures read every 15 seconds<br/>after the delay"]
    model --> layers["Layers and height<br/>(DisplayLayerProgress)"]
    temps --> finish{"Print done, failed<br/>or canceled"}
    layers --> finish
    finish --> mode{"Capture mode<br/>and minimum duration"}
    mode -->|"skipped"| none["Nothing stored"]
    mode -->|"captured"| collect["Slicer settings from the G-code<br/>image (preview or webcam)<br/>filament (Spool Manager Extended)<br/>temperatures and costs"]
    collect --> db[("Database<br/>SQLite or MySQL/MariaDB")]
    db --> dialog["Edit dialog<br/>(if set for this result)"]
    sme["Spool Manager Extended<br/>usage booked after the print"] -.->|"updates filament and cost"| db
```

The recorded temperature is the target the bed and the nozzle had for most of the print.
The time the print does not move on does not count: while the nozzle waits for the bed or
a heated chamber, or during a pause. On a tool changer with Klipper (Moonraker), the time a
head waits for its next turn does not count either.

## Print job table

![Print job table with filament, notes, costs and images](../assets/img/print-job-table.png)

The **Print Job History Extended** tab has two sub-tabs: **Print jobs**, the table described
here, and the [**Calendar**](#print-calendar).

The table lists the recorded jobs, newest first. Each row shows the
result, user, start and end time, duration, file with size, temperatures, height and layers,
filament use, the note, the total cost and the image.

- **Sort by** name or date, **Show prints** all, only successful or only failed.
- **Timeframe** narrows the list to a period; **Search…** filters by text.
- The table icon on the right picks which columns are shown.
- **Pagesize** sets the rows per page; **Total** counts the matching jobs.
- Clicking a row opens the [edit dialog](#editing-a-print-job).

The links on the left act on all jobs or on the selected ones (checkbox in the first
column):

| Link | Does |
| --- | --- |
| Add Printjob | records a job by hand |
| Statistic | opens the [statistics](#statistics) of the shown jobs |
| CSV Export | downloads all jobs, or only the selected ones |
| Report | opens the report of all jobs, or only the selected ones |
| Compare selected | [compares the slicer settings](#comparing-slicer-settings) of two or more jobs |
| Delete selected | deletes the selected jobs after asking |

## Print calendar

![Print calendar: month view](../assets/img/print-calendar-month.png)

The **Calendar** sub-tab shows what was printed when, and how it went. ‹ and › move by a month
(or a year), **Today** jumps back, **Month** and **Year** switch the view. With several
instances in one database, **Instance:** picks one; it is the same filter as the table's.

- **Month**: each print is a chip on the day it started (the server's clock, as in the table):
  green ✓ successful, red ✗ failed, grey ⊘ canceled. Hovering shows file, result, start and
  end, duration and instance; clicking opens the [edit dialog](#editing-a-print-job). A day
  shows up to three chips, **+N more** the rest. The line above the grid counts the prints of
  the month: results, print time and filament.
- **Year**: one small month per card, each day shaded by its number of prints (1, 2–3, 4–5,
  6 or more), a red dot marks a day with a failed or canceled print. Clicking a day or a month
  name opens that month.

![Print calendar: year view](../assets/img/print-calendar-year.png)

Clicking a day's number, or **+N more**, opens the list of that day's prints. A print in
the list opens its edit dialog; closing it returns to the list. **Show in job list** switches
to the table with the timeframe set to that day.

![Prints of one day](../assets/img/print-calendar-day.png)

## Editing a print job

![Edit dialog of a print job: general tab](../assets/img/edit-print-job.png)

The header shows the file, the result icon, start, end and duration, height and layers, and
the temperatures. Clicking the result icon changes the result (success or failed).

- **General**: spool, vendor and material, used and calculated length and the used weight.
  These values are kept in this plugin only; they are not written back to the spool
  manager.
- **Tool measurement**: one row per tool for prints with several extruders.
- **Costs**: total, filament, electricity, printer, spare parts and one named other cost.
  The total adds them up. Spare parts come from Maintenance Manager Pro Plus when tracked parts
  with a price and an expected life wore during the print; they can also be typed in.

![Edit dialog of a print job: costs tab](../assets/img/edit-print-job-costs.png)

Below the tabs is the note editor. Under it, **Slicer Settings**, **Maintenance Report** and
**Technical Log** open the job's slicer settings, what the print wore (with
Maintenance Manager Pro Plus) and the plugin's log of the print as text; each link shows only
when the job has that data. On the right, **Capture** shows the webcam stream and
**Take snapshot** keeps the picture, **Delete Image** removes the image and
**Choose Image / Upload** replaces it.

The buttons at the bottom delete the job, open its **Report**, and **Select for printing**
loads the job's file again when it is still available. A file or folder moved or renamed in
OctoPrint is still found; the job keeps showing the name it was printed with. **Save** stores
the changes.

## Statistics

![Statistics of all print jobs](../assets/img/statistics.png)

**Statistic** sums up the jobs that match the current filter and timeframe: count, results,
first and last date, total duration, used length and weight, file size, and how often each
material and spool was used. Recorded jobs count per tool; jobs imported from CSV count with
the totals of their row.

## Comparing slicer settings

![Slicer settings of two print jobs side by side](../assets/img/compare-slicer-settings.png)

Select two or more jobs and click **Compare selected**. The dialog lists every slicer setting
read from the G-code side by side; values that differ from the first job are red, settings a
job lacks are blue. The
settings are read with the expressions in [Configuration](Configuration.md#slicer-settings-and-plugin-check),
which match PrusaSlicer-style comments (`; key = value`) by default.

## Reports

**Report** renders the selected jobs, all jobs, or a single job from its edit dialog with a
Jinja template and opens it in a new browser tab, ready to print or save as PDF. The
templates can be replaced in [Configuration](Configuration.md#report).

## CSV export and import

**CSV Export** downloads the jobs as a CSV file. The import is in the settings, see
[Export / Import](Configuration.md#export--import). A backup of the database is made before
every import.

## Optional plugins

![Optional plugins hint](../assets/img/missing-plugins.png)

Two plugins unlock data this plugin cannot collect on its own. If either is missing, a hint
points at it once; **disable optional plugin check** or the setting in
[Configuration](Configuration.md#slicer-settings-and-plugin-check) turns it off.

- [Spool Manager Extended](https://github.com/Ajimaru/OctoPrint-SpoolManagerExtended) (2.0.0+,
  including its alpha, beta and dev builds): filament usage, spool assignment and material
  cost
- [Tasmota](https://plugins.octoprint.org/plugins/tasmota/): measured electricity cost

These are used when present and never asked for:

- [DisplayLayerProgress](https://plugins.octoprint.org/plugins/DisplayLayerProgress/)
  (1.26.0+): printed layers and height
- [Cura Thumbnails](https://plugins.octoprint.org/plugins/UltimakerFormatPackage/) and
  [PrusaSlicer Thumbnails](https://plugins.octoprint.org/plugins/prusaslicerthumbnails/):
  preview image of older uploads
- [CostEstimation](https://plugins.octoprint.org/plugins/costestimation/): its cost settings
  are imported once
- [PrintHistory](https://plugins.octoprint.org/plugins/printhistory/): import source for its
  recorded jobs
- [Maintenance Manager Pro Plus](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus):
  the maintenance report of each print (wear and the maintenance tasks it moved) and the
  spare parts cost of the print

Filament tracking is on whenever Spool Manager Extended is installed. Configurations still
naming FilamentManager or Spoolman are migrated forward automatically.

## Migrating from PrintJobHistory

This plugin uses its own identifier, so it can be installed **alongside** the original
[PrintJobHistory](https://github.com/vojtakaniok/OctoPrint-PrintJobHistory) plugin. Both keep
separate databases, snapshots and settings.

To adopt the data of an existing PrintJobHistory install, open *Settings → Print Job History
Extended*. While there is something to migrate, a banner offers a migration dialog;
afterwards it stays reachable under the *Storage* tab. The dialog shows what the old database
holds and lets you pick what to copy: the database and snapshots are preselected, backups
are not. Settings can be copied along, except those pointing at the old plugin's data
folder.

- Files are **copied, never moved**; the original plugin keeps working with its own data.
- If this install already has print jobs, the migration stops and asks before replacing
  anything. Replaced files are kept as `<name>.pre-migration-<timestamp>`.
- Each migration can be **undone** (data and settings separately) from the same dialog.
  Undoing the data puts back the database from before the migration: print jobs recorded
  since then are lost, so the dialog asks first.
- The plugin holds its database open while running, so a migration ends with a prompt to
  **restart OctoPrint**; the copied print jobs only appear afterwards.

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| A print is missing | the capture mode skips its result, or it was shorter than *Ignore prints shorter than* |
| No filament data | Spool Manager Extended is not installed or no spool was selected |
| No electricity cost | no Tasmota plug or price per kWh set, or Tasmota does not poll the plug often enough |
| No printer cost | purchase price, lifespan and maintenance per hour must all be set |
| No image | the file has no preview and no snapshot webcam is configured |
| No slicer settings in Compare | the G-code comments do not match the slicer settings expressions; for a file on the printer, the print ended within 30 seconds, the printer does not tell the file's name, or the connection cannot download files |
| Jobs of another instance are hidden | in a shared external database each instance shows the jobs stored under its instance name |
