"""Exception types shared across the processing layer."""


class Cancelled(Exception):
    """Raised when the user cancels a running job."""


class ProcessingError(Exception):
    """A user-facing processing failure. The message is shown verbatim in the UI."""


class ValidationError(ProcessingError):
    """The input file is missing, of the wrong type, or malformed."""


class DependencyMissing(ProcessingError):
    """A required local engine (Ghostscript, Tesseract, Office...) is not available."""
