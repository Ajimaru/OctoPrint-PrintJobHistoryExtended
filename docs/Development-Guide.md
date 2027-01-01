# Development Guide

How Print Job History Extended is built and how to work on it. Function-level documentation
generated from the docstrings and JSDoc comments is on the [Code Reference][code-reference]
page.

## Setup

```bash
git clone https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended.git
cd OctoPrint-PrintJobHistoryExtended
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt   # OctoPrint, the plugin (editable), pytest, pre-commit
pre-commit install                    # lint and format hooks, the same ones CI runs

pytest -q octoprint_PrintJobHistoryExtended/test
pre-commit run --all-files
```

`pre-commit run --all-files` reports `don't commit to branch` as **Failed** while `main`,
`master`, `dev` or `testing` is checked out: the `no-commit-to-branch` hook blocks direct
commits to those branches on purpose. Work on a feature branch, or skip that hook for a
one-off check: `SKIP=no-commit-to-branch pre-commit run --all-files`.

Python lines are limited to 90 characters, comments, docstrings and strings included
(`ruff.toml`, `.flake8` and `.editorconfig` agree). The `ruff-check` hook and CI reject
longer lines, and `ruff format` does not wrap comments or strings, so break those by hand:
long strings by implicit concatenation, long dict values in parentheses. `# noqa: E501` is
only for what cannot be broken, such as URLs, long regexes or hex test data.

Every module, public class, function and method needs a docstring, and every named
JavaScript function, class and method a JSDoc block: they are what the
[Code Reference][code-reference] shows. The `check-code-docs` hook and CI reject code
without them; anonymous callbacks passed as object properties (`success:`, `read:`, ...)
are exempt. Check the whole plugin with `python .github/scripts/check_code_docs.py`.

The plugin needs OctoPrint 2.x: `__plugin_check__` refuses to load on 1.x. OctoPrint is
deliberately not a package requirement, so pip never upgrades a 1.x install. Runtime
dependencies are `peewee`, `pillow`, and `pymysql` with `cryptography` for MySQL/MariaDB. CI runs the tests on every supported Python version
(3.9–3.15) and builds and loads the plugin.

## Project layout

| Path | Responsibility |
| --- | --- |
| `octoprint_PrintJobHistoryExtended/__init__.py` | Plugin class: events, print start and end, filament, temperatures, costs, image, settings, hooks. |
| `api/PrintJobHistoryExtendedAPI.py` | Blueprint routes: table, edit, snapshots, statistics, compare, reports, CSV, database, legacy migration. |
| `api/TransformPrintJob2JSON.py` | Print job models to JSON for the browser. |
| `DatabaseManager.py` | peewee database (SQLite or MySQL/MariaDB), scheme upgrades, backups, queries, statistics. |
| `models/` | Print job, filament, temperature, cost and metadata models (tables `pjh_<model>`). |
| `CameraManager.py` | Webcam snapshots, slicer previews and uploaded images as files. |
| `services/` | Print job service and slicer settings comparison. |
| `common/` | Settings keys, slicer settings reader (local and printer-hosted files), queries to Klipper, API requests that start a print, CSV export and import, SQL dump reader, reasons of failed database connections, names of downloaded files, camera settings migration, string and date helpers. |
| `templates/` | Tab, dialogs, settings, legacy migration dialog and the two default report templates. |
| `static/js/PrintJobHistoryExtended.js` | Main view model: table, dialogs, settings, plugin messages. |
| `static/js/PrintJobHistoryExtended-*.js` | API client, one file per dialog (edit, statistic, compare, import, plugin check, message, legacy migration), the table settings kept in the browser (`-BrowserStore.js`), the notification about a pending scheme upgrade (`-SchemeNotice.js`) and the shared Export / Import tab (`-transfer.js`). |
| `static/js/TableItemHelper.js`, `ResetSettingsUtilV3.js` | Paging, sorting and filtering of the table; the settings reset button. |
| `static/js/settings_help.js`                             | The "?" icons with help texts in the settings (`help()` macro in the template). |
| `test/` | pytest suite. |
| `3rdPartySoftware/` | Sources of the bundled Quill, Day.js and jQuery DateTimePicker, see `THIRD_PARTY_NOTICES.md`. |
| `translations/`     | Babel catalogs (see `translations/README.txt`).                                               |

## Architecture

```mermaid
flowchart LR
    subgraph octoprint["OctoPrint"]
        events["Events<br/>PrintStarted / Done / Failed / Cancelled"]
        files["File manager<br/>G-code, previews"]
        printer["Printer<br/>temperatures"]
        action["Action hook<br/>pjhTakeSnapshot"]
    end
    subgraph plugins["Other plugins"]
        sme["Spool Manager Extended<br/>usage booked"]
        dlp["DisplayLayerProgress<br/>layer / height"]
        tasmota["Tasmota<br/>energy"]
    end
    events --> plugin["Plugin<br/>current print job"]
    printer --> plugin
    dlp --> plugin
    sme --> plugin
    tasmota --> plugin
    files --> slicer["Slicer settings reader"]
    files --> camera["CameraManager<br/>preview / snapshot"]
    action --> camera
    slicer --> plugin
    plugin --> db[("DatabaseManager<br/>SQLite or MySQL/MariaDB")]
    camera --> snaps[("snapshots/")]
    plugin -->|"plugin messages"| ui["Browser<br/>tab and dialogs"]
    ui -->|"REST"| api["Blueprint API"]
    api --> db
    api --> snaps
```

- **One job at a time:** `PrintStarted` creates the current print job; temperatures are read
  every 15 seconds after the configured delay, layer and height come from
  DisplayLayerProgress events.
  For a file stored on the printer, calculated filament, preview and slicer settings are read
  30 seconds after the start, since the printer storage may be gone when the print ends.
  Pauses are taken from `PrinterStateChanged`, since not every connector sends
  `PrintPaused`. Another `PrintStarted` for the same file goes on with the job unless the
  printer was idle in between, and `PAUSED` straight to `OPERATIONAL` is a cancel the
  connector did not report. A pause ends when the printer prints again, not at `RESUMING`,
  and the duration ends at `CANCELLING`: the Moonraker connector reports the end only once
  the printer rests. That connector does not report a pause at the printer itself either:
  `_noteKlipperPause()` takes it from Klipper's total and print duration, which drift apart
  meanwhile, and the longer of both pause times counts.
  `PrintDone`, `PrintFailed` and `PrintCancelled` finish it: the capture mode and the minimum
  duration decide whether it is stored, then the slicer settings, image, filament,
  temperatures and costs are added and the job is saved.
- **Print temperature:** `_collectTemperatureSample()` counts per sensor how often each
  target was seen, and the most frequent one is stored. Only samples between which the file
  position or the completion changed count: a nozzle that waits at a lower target for a
  heated chamber may do so for longer than the print takes. Of a tool changer with Klipper,
  only the samples in which a head was the active one count, since a head waits at a lower
  target for its next turn. OctoPrint does not know the active head, so `queryKlipper()`
  (`common/KlipperStatus.py`) asks for it through the Moonraker connector's connection. If
  none of its samples counts, all of a sensor's samples do.
- **An end before the print:** until the printer prints, the Bambu connector may report the
  end of the print before as the end of the new one, and then its start again. That a print is
  done is ignored as long as the printer has not reported `PRINTING`, for up to ten minutes
  after the start. A cancel may be a real one, so it is stored and removed again
  (`printJobRemoved`) when the same print starts within a minute. Both only apply to a print
  that started while the printer was `OPERATIONAL`; the other connectors change the state
  first, and a print found running after a reconnect may have printed before.
- **The file of a print on the printer:** a connector may report one start twice, the second
  time without the file's folder and size, so the first start counts until the printer prints.
  A print started at the printer is reported under the name of the job before, or as `???`;
  the file the connector selects next (`FileSelected` without an owner) becomes the job's.
  Reports of other plugins match with or without the folder. A file missing in the printer's
  listing is read where the connector says it is; only when the printer refuses it (`550`),
  the newest file of that name in any folder is taken.
- **User:** the owner or user `PrintStarted` names. The Moonraker connector drops both, so
  the user of the last API request that starts a print (`isPrintStart()` in
  `common/PrintStartRequest.py`) is taken then, if it is not older than ten minutes. Each
  request counts for one print.
- **Filament after the fact:** Spool Manager Extended books the usage after the print and sends
  `plugin_spoolmanagerextended_print_job_usage_booked`; the plugin then updates filament and
  cost of the stored job and tells the browser (`filamentUsageArrived`).
- **Maintenance report:** Maintenance Manager Pro Plus fires
  `plugin_MaintenanceManagerProPlus_job_maintenance_report` when a print ends; the plugin
  keeps the JSON in `maintenanceReport` of the waiting job and tells the browser
  (`maintenanceReportArrived`). The dialog shows it as text through
  `window.MaintenanceManagerProPlusReport.text()`, or as raw JSON without that plugin.
  A report with `partsCost` (parts with a price and an expected life) sets the job's
  `sparePartsCost` and adds it to the total; without one the costs stay as they are.
- **Database:** `DatabaseManager` owns the connection; the scheme version is
  `CURRENT_DATABASE_SCHEME_VERSION` (13). An older local database is backed up and upgraded
  at start-up; an external one, which several instances may share, only with the button in
  the Storage tab. `_executeWithRetry()` repeats what a broken connection interrupted, on a
  new connection and without touching those of other threads. The end of a print waits up to
  `STORE_PRINT_JOB_TIMEOUT_IN_SECONDS` for a server that is gone. Queries for the browser go
  through `_read()`, which sends a message there if they fail.
- **Images** are files in `data/PrintJobHistoryExtended/snapshots/`, named after the start
  time, never stored in the database. A webcam snapshot asked for with `M118` and still in
  progress when the print ends is waited for, so that no second one replaces it.
- **Pending edit dialog:** the job whose dialog has not been closed yet is kept in
  `data/PrintJobHistoryExtended/pending_print_job_dialog.json`, not in `config.yaml`: a
  settings write after every print made open browsers ask for a page reload.
  `/confirmPrintJobDialog` clears it.

## Hooks and events

| Hook or event | Used for |
| --- | --- |
| `octoprint.comm.protocol.action` | `//action:pjhTakeSnapshot` from the printer (webcam snapshot) |
| `octoprint.access.permissions` | `VIEW`, `EDIT_JOB`, `DELETE_JOB` |
| `octoprint.server.http.bodysize` | uploads up to 20 MB (`/upload/` routes) |
| `octoprint.server.api.before_request` | who requested the start of a print; no request is answered or refused |
| `octoprint.plugin.softwareupdate.check_config` | update check against the GitHub releases |
| `PrintStarted`, `PrintDone`, `PrintFailed`, `PrintCancelled` | job recording |
| `FileMoved`, `FolderMoved` | the jobs of this instance follow their file, so it can be selected for printing |
| `ClientOpened` | initial data, pending edit dialog, optional plugin hint |
| `DisplayLayerProgress_layerChanged`, `_heightChanged` | layers and height |
| `plugin_spoolmanagerextended_*` | filament usage booked after the print |
| `plugin_MaintenanceManagerProPlus_job_maintenance_report` | maintenance report of the print |

## REST API

All routes are under `/plugin/PrintJobHistoryExtended`. The table routes need *View print job
history*, edits *Edit print jobs*, deletes *Delete print jobs*; database, import and report
template routes need OctoPrint's settings permission.

| Route | Method | Purpose |
| --- | --- | --- |
| `/loadPrintJobHistoryByQuery` | GET | one page of jobs: `from`, `to`, `sortColumn`, `sortOrder`, `filterName`, optional `startDate`, `endDate`, `searchQuery`; `schemeUpgradeNeeded` tells that the external database waits for its upgrade |
| `/storePrintJob/<id>` | PUT | create (`null` as id) or update a job; 404 if it is gone, 500 if it could not be stored |
| `/removePrintJob/<id>` | DELETE | delete a job |
| `/printJobReprintable/<id>` | GET | whether the job's file still exists |
| `/selectPrintJobForPrint/<id>` | PUT | select the job's file for printing |
| `/printJobSnapshot/<name>` | GET | job image |
| `/takeSnapshot/<name>` | PUT | take a webcam snapshot now |
| `/upload/snapshot/<name>` | POST | upload an image |
| `/deleteSnapshotImage/<name>` | DELETE | delete an image |
| `/loadStatisticByQuery` | GET | statistics for the same query as the table |
| `/compareSlicerSettings/` | GET | slicer settings of the given job ids |
| `/singlePrintJobReport/<id>`, `/multiPrintJobReport` | GET | rendered reports (`sample` for sample data) |
| `/uploadPrintJobReport/<type>`, `/downloadPrintJobReportTemplate/<type>`, `/resetPrintJobReportTemplate/<type>` | POST, GET, PUT | report templates (`single`, `multi`) |
| `/exportPrintJobHistory/<type>` | GET | CSV export |
| `/sampleCSV`, `/importCSV` | GET, POST | CSV sample and import (`file`, `importCSVMode`: `append` or `replace`); the progress comes as `csvImportStatus` |
| `/importDatabaseFile`, `/importDatabaseDump` | POST | import of a `.db` file (local database) or an SQL dump (external database): `file`, `importMode`; answers with `importedPrintJobCount`, `skippedExistingCount` and `skippedOtherInstanceCount` |
| `/downloadDatabase`, `/createDatabaseBackup`, `/createImportBackup`, `/downloadDatabaseBackup/<name>`, `/exportDatabaseDump` | GET, PUT | database file and backups; `purpose` (`import`, `upgrade`) names the download |
| `/deleteDatabase/<type>` | POST | `internal` empties the local database, `external` deletes this instance's jobs and those without an instance name from the database in the request; both answer with the number of deleted jobs (`deletedJobCount`) |
| `/testDatabaseConnection`, `/loadDatabaseMetaData`, `/copyDatabase`, `/upgradeDatabaseScheme`, `/loadKnownInstances` | PUT, GET, POST | external database; `activeDatabase` (`internal` or `external`) in the metadata names the one in use; copying answers with `copiedJobCount` and `skippedJobCount` (jobs that were already there) |
| `/legacyMigrationStatus`, `/legacyDatabasePreview`, `/legacySettingsComparison`, `/migrateFromLegacy`, `/applyLegacySettings`, `/undoLegacyMigration/<kind>` | GET, PUT | migration from PrintJobHistory |
| `/confirmMessageDialog`, `/confirmPrintJobDialog`, `/deactivatePluginCheck`, `/forceCloseEditDialog` | PUT | dialog state |

### Plugin messages

The server pushes to the browsers with `send_plugin_message`; `action` names the message:
`initalData`, `printFinished`, `showPrintJobDialogAfterClientConnection`, `reloadTableItems`,
`closeEditDialog`, `printJobImageUpdated`, `filamentUsageArrived`, `csvImportStatus`,
`missingPlugin`, `showMessageConfirmDialog`, `messagePopUp` and `errorPopUp`.

## Translations

English and German are included; the interface follows OctoPrint's language setting.

- Templates mark text with `{{ _("…") }}`, the JavaScript with `gettext()`. Sentences with
  values use placeholders, `_.sprintf(gettext("… %(name)s …"), {name: …})`, never concatenated
  pieces. In templates a literal `%` is written `%%`.
- The Export / Import module receives gettext as `t()`; `babel.cfg` extracts it as a keyword.
- `gettext` only exists once OctoPrint has started: call it inside functions or getters, never
  while a script loads.
- Stays English: the print job report templates (users replace them with their own), CSV column
  names (the import matches them) and messages the server sends. Exception: the reasons of a
  failed database connection (`common/ErrorMessages.py`). They are marked with `N_()`, and the
  browser translates them.
- Strings OctoPrint itself translates (Save, Cancel, …) take OctoPrint's German wording. All
  catalogs are merged at runtime, so a different translation would also change OctoPrint's own
  interface.
- The catalogs are `translations/messages.pot` and
  `translations/<locale>/LC_MESSAGES/messages.po` with its compiled `.mo`. Both files are copied
  to `octoprint_PrintJobHistoryExtended/translations/`: templates read the `.mo`, the JavaScript
  strings come from the `.po`. `translations/README.txt` has the pybabel commands.
- The Translations job of the CI workflow fails when `messages.pot` or a catalog no longer
  matches the sources.

## Releases

The version lives only in `pyproject.toml`. Pushing a tag `vX.Y.Z` that matches it
runs `release.yaml`, which builds wheel, sdist and the plugin zip and creates a draft
release; publish it by hand. Tags with `a`, `b`, `rc` or `dev` become pre-releases.

## Documentation and wiki sync

`docs/` is the source of this wiki: every `docs/*.md` file is a wiki page and the filename is
the page name. The `wiki-sync` workflow copies them to the wiki on every push to the release
or the development branch that touches the docs, the screenshots or the code, and regenerates
the [Code Reference][code-reference] from the docstrings and JSDoc comments,
leaving out the `test/` and `tests/` folders. Edits made directly in the wiki are
overwritten by the next sync; change the file under `docs/` instead, and link another page as
`Page.md`: the sync turns that into a wiki link. `Home`, `_Sidebar` and `_Footer` live only
in the wiki. Preview the generated pages locally with:

```bash
python .github/scripts/build_wiki.py /tmp/wiki-preview
```

[code-reference]: https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/wiki/Code-Reference
