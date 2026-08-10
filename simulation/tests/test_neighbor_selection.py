"""Tests for neighbor selection helper used by the interactive viewer."""

from __future__ import annotations

from pathlib import Path

import pytest

from parsing.parse_output import load_run, neighbors_of, parse_combined_csv

FIXTURES = Path(__file__).resolve().parent / "fixtures"
COMBINED = FIXTURES / "combined_output_sample.csv"


def test_neighbors_of_returns_exact_set_for_paired_particles() -> None:
    run = parse_combined_csv(COMBINED, wraps=False)
    assert neighbors_of(run, 2) == {8}
    assert neighbors_of(run, 8) == {2}


def test_neighbors_of_empty_for_isolated_particle() -> None:
    run = parse_combined_csv(COMBINED)
    assert neighbors_of(run, 1) == set()
    assert neighbors_of(run, 7) == set()


def test_neighbors_of_unknown_id_raises() -> None:
    run = parse_combined_csv(COMBINED)
    with pytest.raises(ValueError, match="Unknown particle id"):
        neighbors_of(run, 999)


def test_neighbors_of_matches_split_and_combined() -> None:
    combined = load_run(COMBINED, wraps=False)
    split = load_run(FIXTURES)
    for pid in range(1, 11):
        assert neighbors_of(combined, pid) == neighbors_of(split, pid)
