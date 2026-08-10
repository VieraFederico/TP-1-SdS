"""Tests for combined / split CIM output parsers."""

from __future__ import annotations

from pathlib import Path

import pytest

from parsing.parse_output import (
    load_run,
    parse_combined_csv,
    parse_split_dir,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
COMBINED = FIXTURES / "combined_output_sample.csv"


def test_parse_combined_sample_shape_and_pair() -> None:
    run = parse_combined_csv(COMBINED, wraps=False)
    assert run.n == 10
    assert run.l == 20.0
    assert run.wraps is False
    assert len(run.particles) == 10
    assert run.neighbors[2] == [8]
    assert run.neighbors[8] == [2]
    for pid in (1, 3, 4, 5, 6, 7, 9, 10):
        assert run.neighbors[pid] == []


def test_parse_combined_does_not_treat_geometry_as_neighbors() -> None:
    run = parse_combined_csv(COMBINED)
    # Geometry floats must never appear as neighbor ids.
    for nids in run.neighbors.values():
        for nid in nids:
            assert isinstance(nid, int)
            assert nid in {p.id for p in run.particles}


def test_parse_split_dir_matches_combined() -> None:
    combined = parse_combined_csv(COMBINED, wraps=False)
    split = parse_split_dir(FIXTURES)
    assert split.n == combined.n
    assert split.l == combined.l
    assert split.wraps is False
    assert {p.id for p in split.particles} == {p.id for p in combined.particles}
    assert split.neighbors[2] == [8]
    assert split.neighbors[8] == [2]
    assert split.timings is not None
    assert split.timings[0]["n"] == 10
    assert split.timings[0]["wraps"] is False
    assert split.metadata is not None
    assert split.metadata["wraps"] is False


def test_load_run_auto_detects_file_and_dir() -> None:
    from_file = load_run(COMBINED, wraps=False)
    from_dir = load_run(FIXTURES)
    assert from_file.n == from_dir.n == 10
    assert from_file.neighbors[2] == from_dir.neighbors[2] == [8]


def test_parse_combined_rejects_duplicate_ids(tmp_path: Path) -> None:
    bad = tmp_path / "bad.csv"
    bad.write_text(
        "2\n"
        "10\n"
        "1,1.0,1.0,0.25\n"
        "1,2.0,2.0,0.25\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate particle ids"):
        parse_combined_csv(bad)


def test_parse_combined_rejects_coord_outside_domain(tmp_path: Path) -> None:
    bad = tmp_path / "bad.csv"
    bad.write_text(
        "1\n"
        "10\n"
        "1,10.0,1.0,0.25\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="outside \\[0, L\\)"):
        parse_combined_csv(bad)


def test_parse_combined_rejects_unknown_neighbor(tmp_path: Path) -> None:
    bad = tmp_path / "bad.csv"
    bad.write_text(
        "1\n"
        "10\n"
        "1,1.0,1.0,0.25,99\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unknown neighbor id"):
        parse_combined_csv(bad)


def test_parse_combined_accepts_zero_neighbor_rows(tmp_path: Path) -> None:
    ok = tmp_path / "ok.csv"
    ok.write_text(
        "2\n"
        "5\n"
        "1,1.0,1.0,0.24\n"
        "2,2.0,2.0,0.25\n",
        encoding="utf-8",
    )
    run = parse_combined_csv(ok)
    assert run.neighbors[1] == []
    assert run.neighbors[2] == []


def test_parse_combined_n_mismatch(tmp_path: Path) -> None:
    bad = tmp_path / "bad.csv"
    bad.write_text(
        "3\n"
        "5\n"
        "1,1.0,1.0,0.24\n"
        "2,2.0,2.0,0.25\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="header N=3"):
        parse_combined_csv(bad)


def test_load_run_missing_path(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Path not found"):
        load_run(tmp_path / "nope.csv")