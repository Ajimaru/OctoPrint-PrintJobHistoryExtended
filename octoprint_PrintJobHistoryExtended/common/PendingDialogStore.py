"""
Remembers the print job whose edit dialog is still to be shown after a print.

Kept in a small file in the plugin data folder instead of config.yaml: every write there
changes OctoPrint's config hash, and open browsers then ask for a page reload on their
next reconnect.
"""

import json
import logging
import os
import threading

from octoprint.util import atomic_write

FILE_NAME = "pending_print_job_dialog.json"


class PendingDialogStore:
    """Remember the print job whose dialog is still to be shown, across restarts."""

    def __init__(self, dataFolder, logger=None):
        self._path = os.path.join(dataFolder, FILE_NAME)
        self._logger = logger or logging.getLogger(__name__)
        self._lock = threading.Lock()

    def get(self):
        """The id of the job waiting for its dialog, or None."""
        with self._lock:
            try:
                with open(self._path, encoding="utf-8") as file:
                    databaseId = json.load(file).get("databaseId")
            except FileNotFoundError:
                return None
            except (OSError, ValueError, AttributeError) as e:
                self._logger.warning("Could not read " + self._path + ": " + str(e))
                return None
            # bool is an int subclass, but never a valid id
            if isinstance(databaseId, int) and not isinstance(databaseId, bool):
                return databaseId
            return None

    def set(self, databaseId):
        """Store the id of the job whose dialog is pending."""
        with self._lock:
            try:
                with atomic_write(self._path, mode="wt", encoding="utf-8") as file:
                    json.dump({"databaseId": int(databaseId)}, file)
            except Exception as e:
                self._logger.error("Could not write " + self._path + ": " + str(e))

    def clear(self):
        """Forget the pending dialog."""
        with self._lock:
            try:
                os.remove(self._path)
            except FileNotFoundError:
                pass
            except OSError as e:
                self._logger.error("Could not remove " + self._path + ": " + str(e))
