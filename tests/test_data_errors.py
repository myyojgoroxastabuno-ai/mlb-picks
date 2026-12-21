"""Tests for src/data/errors.py: every data problem is a DataError, so manage.py explains it plainly."""

from __future__ import annotations

from src.data.errors import DataError
from src.data.fetch import FetchError, FetchNetworkError
from src.data.mlb_api import MlbDataError
from src.data.parks import ParksFileError
from src.data.players import RegisterFormatError
from src.data.retrosheet import RetrosheetFormatError
from src.data.teams import UnknownTeamError


def test_every_data_error_is_a_data_error() -> None:
    for kind in (FetchError, FetchNetworkError, MlbDataError, ParksFileError, RegisterFormatError,
                 RetrosheetFormatError, UnknownTeamError):
        assert issubclass(kind, DataError), kind.__name__
