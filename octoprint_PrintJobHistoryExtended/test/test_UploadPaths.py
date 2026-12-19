"""
Tests that the upload routes only move files OctoPrint stored and only into their folder.

The routes take the uploaded file's path from a form field and, for snapshots, the target
name from the URL. Both are checked: the source must lie in the system temp folder, where
OctoPrint keeps uploads, and the snapshot must stay in the snapshot folder.
"""

import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace

import flask

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from octoprint_PrintJobHistoryExtended.api.PrintJobHistoryExtendedAPI import (  # noqa: E402,E501
    PrintJobHistoryExtendedAPI,
    resolvedInside,
)


class TestResolvedInside(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.folder = os.path.join(self.base, "snapshots")
        os.makedirs(self.folder)

    def tearDown(self):
        shutil.rmtree(self.base)

    def test_a_file_in_the_folder_is_accepted(self):
        path = os.path.join(self.folder, "20260101-120000.jpg")
        self.assertEqual(os.path.realpath(path), resolvedInside(path, self.folder))

    def test_parent_references_cannot_leave_the_folder(self):
        path = os.path.join(self.folder, "..", "outside.jpg")
        self.assertIsNone(resolvedInside(path, self.folder))

    def test_a_folder_sharing_the_name_prefix_is_outside(self):
        sibling = self.folder + "-other"
        os.makedirs(sibling)
        self.assertIsNone(resolvedInside(os.path.join(sibling, "x.jpg"), self.folder))

    def test_a_symlink_pointing_out_of_the_folder_is_rejected(self):
        link = os.path.join(self.folder, "link")
        os.symlink(self.base, link)
        self.assertIsNone(resolvedInside(os.path.join(link, "x.jpg"), self.folder))

    def test_the_folder_itself_is_not_a_file_inside_it(self):
        self.assertIsNone(resolvedInside(self.folder, self.folder))


class TestUploadedFileLocation(unittest.TestCase):
    def setUp(self):
        self.app = flask.Flask(__name__)
        settings = SimpleNamespace(global_get=lambda path: "path")
        self.api = SimpleNamespace(_settings=settings)

    def location(self, form):
        with self.app.test_request_context(method="POST", data=form):
            return PrintJobHistoryExtendedAPI._uploadedFileLocation(self.api)

    def test_a_file_in_the_temp_folder_is_returned(self):
        handle, path = tempfile.mkstemp(prefix="octoprint-file-upload-")
        os.close(handle)
        try:
            self.assertEqual(os.path.realpath(path), self.location({"file.path": path}))
        finally:
            os.remove(path)

    def test_a_path_outside_the_temp_folder_is_ignored(self):
        outside = os.path.dirname(os.path.abspath(__file__))
        self.assertIsNone(self.location({"file.path": os.path.join(outside, "x.csv")}))

    def test_a_request_without_upload_is_ignored(self):
        self.assertIsNone(self.location({"importCSVMode": "add"}))


if __name__ == "__main__":
    unittest.main()
