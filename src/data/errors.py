"""The one error every data problem shares, so manage.py can explain it in plain words.

Each data file raises its own kind (a failed download, a Retrosheet file in a new layout,
an unknown team code...), and each is a DataError. The message always says what went
wrong and what to do, so manage.py prints it without the technical details.
"""

from __future__ import annotations


class DataError(Exception):
    """A data source or data file problem, with a message that says what to do."""
