"""Tests for the "Export / Import" tab in the settings dialog."""

import re
from pathlib import Path

import jinja2
import pytest

import octoprint_PrintJobHistoryExtended as plugin_module

TEMPLATE = "PrintJobHistoryExtended_settings.jinja2"
COLUMNS = [
    {"label": "File Name", "mandatory": True, "description": ""},
    {"label": "Note", "mandatory": False, "description": "plain text"},
]


@pytest.fixture(scope="module")
def html():
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(Path(plugin_module.__file__).parent / "templates"),
        autoescape=True,
    )
    return env.get_template(TEMPLATE).render(
        _=lambda text: text,
        url_for=lambda endpoint, **values: (
            "/K9/" + endpoint + str(sorted(values.items()))
        ),
        plugin_PrintJobHistoryExtended_csvColumns=COLUMNS,
    )


@pytest.fixture(scope="module")
def tab(html):
    start = html.index('id="tab-pjhe-Export-Import"')
    return html[start : html.index('id="tab-pjhe-Storage"', start)]


def test_the_uploads_work_below_a_path_prefix(html):
    urls = re.findall(r'data-url="([^"]*)"', html)

    assert len(urls) == 2
    for url, reportType in zip(urls, ("single", "multi"), strict=True):
        assert url.startswith(
            "/K9/plugin.PrintJobHistoryExtended.post_uploadPrintJobReportTemplate"
        )
        assert reportType in url


def test_the_sections_have_the_order_of_the_other_plugins(tab):
    assert re.findall(r"<h5[^>]*>(.*?)</h5>", tab) == [
        "Export",
        "Import",
        "CSV Import",
        "Database File Restore (.db)",
        "SQL Dump Import (.sql)",
        "CSV format",
    ]


@pytest.mark.parametrize(
    "name, accept, shown",
    [
        ("csv", ".csv", "canImport"),
        ("database", ".db", "hasDatabaseFile"),
        ("dump", ".sql", "hasDump"),
    ],
)
def test_each_import_has_both_modes(tab, name, accept, shown):
    section = next(
        part
        for part in tab.split('class="pjhe_transfer"')[1:]
        if f"with: transfer.{name}" in part
    )

    assert f"visible: transfer.{shown}" in section
    assert re.findall(r'value="(\w+)"', section) == ["append", "replace"]
    assert f'accept="{accept}"' in section


def test_the_columns_come_from_the_code(tab):
    mandatory, other = tab.split("Mandatory columns:")[1].split("Other columns:")

    assert "<code>File Name</code>" in mandatory
    assert "<code>Note</code>" in other
    assert "plain text" in other
