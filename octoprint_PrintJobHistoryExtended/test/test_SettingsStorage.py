"""Tests for the "Storage" tab in the settings dialog."""

import re
from pathlib import Path

import octoprint_PrintJobHistoryExtended as plugin_module

PACKAGE_DIR = Path(plugin_module.__file__).parent
TEMPLATE = PACKAGE_DIR / "templates" / "PrintJobHistoryExtended_settings.jinja2"
VIEW_MODEL = PACKAGE_DIR / "static" / "js" / "PrintJobHistoryExtended.js"


def read_storage_tab():
    html = TEMPLATE.read_text(encoding="utf-8")
    start = html.index('id="tab-pjhe-Storage"')
    return html[start : html.index('id="tab-pjhe-Debugging"', start)]


def read_buttons(label):
    """The markup of the tab's buttons with this label."""
    parts = read_storage_tab().split("<button")[1:]
    buttons = [part.split("</button>")[0] for part in parts]
    return [button for button in buttons if f'{{{{ _("{label}") }}}}' in button]


def test_each_database_is_selected_in_its_own_section():
    tab = read_storage_tab()

    positions = [
        tab.index(text)
        for text in (
            '{{ _("Instance Name") }}',
            '{{ _("Local SQLite3 Database") }}',
            "checkedValue: false",
            '{{ _("Use local SQLite3 database") }}',
            '{{ _("External Database") }}',
            "checkedValue: true",
            '{{ _("Use external database") }}',
            '{{ _("When using an external database, you will be responsible',
            '{{ _("Database scheme") }}',
            '{{ _("Migration from Print Job History") }}',
        )
    ]
    assert positions == sorted(positions)


def test_the_connection_tests_have_a_plug_that_turns_while_testing():
    buttons = read_buttons("Test Connection")

    assert len(buttons) == 2
    for button in buttons:
        assert 'class="fas fa-plug"' in button
        assert "css: {'fa-spin': databaseTestInProgress}" in button


def test_copying_has_an_icon_and_needs_a_tested_connection():
    (button,) = read_buttons("Copy Print Jobs from Internal DB")

    assert 'class="fas fa-copy"' in button
    assert (
        "enable: databaseExternalTested() && !copyProblem() && !databaseBusy()" in button
    )


def test_the_tab_says_why_the_local_print_jobs_cannot_be_copied():
    # Between the buttons of the external database and the next section.
    tab = read_storage_tab()
    row = tab.index("click: copyDatabaseAction")
    hint = tab.index('<div class="control-group" data-bind="visible: copyProblem">')

    assert row < hint < tab.index('{{ _("Database scheme") }}')
    assert 'class="help-block" data-bind="text: copyProblem"' in tab[hint:]


def test_the_row_ends_with_a_dump_of_the_external_database_in_use():
    parts = read_storage_tab().split("<button")[1:]
    row = parts[parts.index(next(p for p in parts if "copyDatabaseAction" in p)) + 1]
    button = row.split("</button>")[0]

    # It only shows an icon.
    assert "title=\"{{ _('Download SQL dump') }}\"" in button
    assert 'class="icon-download"' in button
    # The server dumps the database in use.
    assert "visible: activeDatabase() == 'external'" in button
    assert "disable: databaseBusy" in button


def test_each_database_has_its_own_delete_button():
    tab = read_storage_tab()

    assert tab.count("deleteDatabaseAction(") == 2
    for databaseType, section in (
        ("internal", tab[: tab.index('{{ _("External Database") }}')]),
        ("external", tab[tab.index('{{ _("External Database") }}') :]),
    ):
        assert f"deleteDatabaseAction('{databaseType}')" in section


def test_the_delete_buttons_say_what_they_delete():
    # They only show an icon.
    parts = read_storage_tab().split("<button")[1:]
    titles = {
        databaseType: part.split("title=\"{{ _('")[1].split("')")[0]
        for part in parts
        for databaseType in ("internal", "external")
        if f"deleteDatabaseAction('{databaseType}')" in part
    }

    assert titles == {
        "internal": "Delete all print jobs in the local database",
        "external": "Delete all print jobs of this instance in the external database",
    }


def test_the_upgrade_button_shows_that_an_upgrade_runs():
    (button,) = read_buttons("Upgrade database scheme")

    assert "visible: databaseSchemeUpgradeInProgress" in button


def test_the_upgrade_asks_before_it_starts():
    script = VIEW_MODEL.read_text(encoding="utf-8")
    start = script.index("self.upgradeDatabaseSchemeAction = function () {")
    action = script[start : script.index("\n        };", start)]

    question, answer = action.split("onproceed:")
    assert "showConfirmationDialog({" in question
    assert "upgradeDatabaseScheme();" in answer
    # Neither the backup nor the upgrade is part of asking.
    assert "upgradeDatabaseScheme();" not in question
    assert "downloadFile(" not in action
    assert "callUpgradeDatabaseScheme(" not in action


def test_deleting_from_the_external_database_waits_for_the_name_it_asks_about():
    parts = read_storage_tab().split("<button")[1:]
    (button,) = [part for part in parts if "deleteDatabaseAction('external')" in part]

    binding = button.split('data-bind="')[1].split('"')[0]
    assert "enable: databaseInstanceName() && !databaseBusy()" in binding


def test_the_migration_is_only_there_while_an_old_installation_is_found():
    tab = read_storage_tab()

    condition = 'data-bind="visible: legacyMigration.status().available"'
    heading = tab.index('{{ _("Migration from Print Job History") }}')
    button = tab.index("legacyMigration.showDialog")
    # Heading and content are hidden together.
    assert condition in tab[tab.rindex("<h5", 0, heading) : heading]
    assert condition in tab[heading:button]


def read_file_help():
    """The "?" text at the location of the local database file."""
    label = '{{ _("Database file location") }}{{ help(_("'
    return read_storage_tab().split(label)[1].split('")) }}')[0]


def test_the_help_of_the_database_file_tells_about_the_backups():
    assert read_file_help().startswith("Before a scheme upgrade and before an import")
    assert "Backupname" not in read_storage_tab()


def test_the_backup_example_is_named_like_a_real_backup(plugin, tmp_path):
    backup = Path(plugin._databaseManager.backupDatabaseFile(str(tmp_path)))

    example = read_file_help().split()[-1]
    # Same name but for the scheme version and the time.
    pattern = re.compile(r"V\d+-\d{8}-\d{4}")
    assert pattern.sub("*", example) == pattern.sub("*", backup.name)
