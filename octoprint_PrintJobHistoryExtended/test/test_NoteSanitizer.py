"""
Tests for cleaning the note HTML of a print job: only the editor's formatting is stored
and sent to the browser - never a script, an event handler or a javascript: link.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from octoprint_PrintJobHistoryExtended.common.NoteSanitizer import (  # noqa: E402
    normalizeLinkUrl,
    sanitizeNoteHtml,
)

# What Quill 2's getSemanticHTML() writes, no-break spaces included.
SEMANTIC = (
    "<p><strong>Good</strong>&nbsp;first&nbsp;layer</p>"
    "<ul><li>brim</li><li>no&nbsp;supports</li></ul>"
    '<p><span style="color: rgb(230, 0, 0);">warped</span>&nbsp;'
    '<a href="https://example.com" rel="noopener noreferrer" '
    'target="_blank">photo</a></p>'
)


class TestSanitizeNoteHtml(unittest.TestCase):
    def test_the_editor_formatting_is_kept(self):
        self.assertEqual(
            "<p><strong>Good</strong> first layer</p>"
            "<ul><li>brim</li><li>no supports</li></ul>"
            '<p><span style="color: rgb(230, 0, 0)">warped</span> '
            '<a href="https://example.com" target="_blank" rel="noopener noreferrer">'
            "photo</a></p>",
            sanitizeNoteHtml(SEMANTIC),
        )

    def test_scripts_handlers_and_other_tags_go(self):
        dirty = (
            '<p onclick="x()">text<script>alert(1)</script>'
            '<img src="x" onerror="alert(1)"><svg onload="alert(1)"></svg>'
            '<iframe src="x"></iframe></p>'
        )
        self.assertEqual("<p>text</p>", sanitizeNoteHtml(dirty))

    def test_unsafe_links_become_text(self):
        for href in ("javascript:alert(1)", "data:text/html,x", ""):
            with self.subTest(href=href):
                self.assertEqual(
                    "<p><span>x</span></p>",
                    sanitizeNoteHtml('<p><a href="%s">x</a></p>' % href),
                )

    def test_links_get_a_scheme(self):
        self.assertIn('href="https://web.de"', sanitizeNoteHtml('<a href="web.de">x</a>'))
        self.assertEqual("https://web.de", normalizeLinkUrl("web.de"))

    def test_empty_values(self):
        self.assertIsNone(sanitizeNoteHtml(None))
        self.assertEqual("", sanitizeNoteHtml(""))


class TestNoteHtmlOnTheWay(unittest.TestCase):
    def test_saving_cleans_the_note(self):
        import logging

        from octoprint_PrintJobHistoryExtended.api.PrintJobHistoryExtendedAPI import (
            PrintJobHistoryExtendedAPI,
        )
        from octoprint_PrintJobHistoryExtended.models.PrintJobModel import PrintJobModel

        class Api(PrintJobHistoryExtendedAPI):
            """The JSON mapping only; the plugin mixin is not set up."""

            def __init__(self):
                self._logger = logging.getLogger("test")

        printJob = PrintJobModel()
        printJob.allTemperatures = []
        Api()._updatePrintJobFromJson(
            printJob,
            {"noteText": "ok", "noteHtml": '<p>ok<img src=x onerror="alert(1)"></p>'},
        )
        self.assertEqual("<p>ok</p>", printJob.noteHtml)


if __name__ == "__main__":
    unittest.main()
