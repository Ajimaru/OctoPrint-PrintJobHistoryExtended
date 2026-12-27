"""Why an import of print jobs is not done."""


class ImportRefusedError(ValueError):
    """An import that cannot be done.

    Attributes:
        reason: Text of the plugin that tells the user why. Never put the text of another
            exception there, it is sent to the browser.
    """

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason
