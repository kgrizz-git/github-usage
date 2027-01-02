# Scan errors shared across scanner modules.


class ScanError(Exception):
    """Fatal scan error; message is printed and the run exits non-zero."""


class PdfHardError(ScanError):
    """PDF scan error that must never downgrade to text fallback."""


class UsageError(Exception):
    """Invalid command line."""
