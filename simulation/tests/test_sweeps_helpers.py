"""Unit tests for pure sweep helpers (do not require Java / JVM)."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from experiments.sweeps import _SWEEP_CATEGORY, _new_sweep_dir, fixed_density_L, parse_number_list
from ui.session import get_chosen_m, load_session, save_chosen_m, session_path
from viz.timing_plots import optimum_m_from_summary, should_use_log_scale, wraps_mode_label


def test_parse_number_list_comma():
    assert parse_number_list("1,2,3") == [1.0, 2.0, 3.0]
    assert parse_number_list(" 10, 20 ,30 ") == [10.0, 20.0, 30.0]


def test_parse_number_list_range_inclusive():
    assert parse_number_list("1:5") == [1.0, 2.0, 3.0, 4.0, 5.0]
    assert parse_number_list("1:10:2") == [1.0, 3.0, 5.0, 7.0, 9.0]


def test_parse_number_list_mixed():
    assert parse_number_list("1, 4:6, 10") == [1.0, 4.0, 5.0, 6.0, 10.0]


def test_parse_number_list_rejects_empty_and_bad_step():
    with pytest.raises(ValueError):
        parse_number_list("")
    with pytest.raises(ValueError):
        parse_number_list("1:5:0")
    with pytest.raises(ValueError):
        parse_number_list("5:1:1")  # step away from stop


def test_fixed_density_L():
    # L = sqrt(N / rho); N=100, rho=1 -> L=10
    assert math.isclose(fixed_density_L(100, 1.0), 10.0)
    assert math.isclose(fixed_density_L(400, 4.0), 10.0)


def test_fixed_density_L_rejects_non_positive():
    with pytest.raises(ValueError):
        fixed_density_L(0, 1.0)
    with pytest.raises(ValueError):
        fixed_density_L(10, 0.0)


def test_should_use_log_scale_heuristic():
    assert should_use_log_scale([1.0, 2.0, 3.0]) is False
    assert should_use_log_scale([1.0, 10.0, 100.0]) is True
    assert should_use_log_scale([0.0, -1.0]) is False


def test_wraps_mode_label():
    assert "periodic" in wraps_mode_label(True).lower()
    assert "walls" in wraps_mode_label(False).lower()
    assert "periodic" in wraps_mode_label("true").lower()


def test_new_sweep_dir_uses_category_and_clear_name(tmp_path: Path):
    path = _new_sweep_dir("m", tmp_path, clear_name="N100_L20_rc1_walls_M1-10")
    assert path.parent.name == _SWEEP_CATEGORY["m"]
    assert "N100_L20_rc1_walls_M1-10_" in path.name
    assert (path / "runs").is_dir()


def test_optimum_m_from_summary_picks_lowest_mean(tmp_path: Path):
    csv_path = tmp_path / "timing_summary.csv"
    csv_path.write_text(
        "n,m,l,rc,wraps,mean_elapsed_ns,std_elapsed_ns,count,density_mode,rho\n"
        "100,1,20,1,false,300.0,1.0,3,free,\n"
        "100,5,20,1,false,100.0,2.0,3,free,\n"
        "100,10,20,1,false,200.0,1.5,3,free,\n",
        encoding="utf-8",
    )
    assert optimum_m_from_summary(csv_path) == 5


def test_optimum_m_from_summary_returns_none_when_all_nan(tmp_path: Path):
    csv_path = tmp_path / "timing_summary.csv"
    csv_path.write_text(
        "n,m,l,rc,wraps,mean_elapsed_ns,std_elapsed_ns,count,density_mode,rho\n"
        "100,1,20,1,false,,,0,free,\n"
        "100,5,20,1,false,,,0,free,\n",
        encoding="utf-8",
    )
    assert optimum_m_from_summary(csv_path) is None


def test_session_save_and_load_chosen_m(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    session_file = tmp_path / ".session.json"
    monkeypatch.setattr("ui.session._SESSION_PATH", session_file)
    assert get_chosen_m() is None
    save_chosen_m(7, "from_m_sweep", sweep_dir=tmp_path / "sweep")
    assert session_path() == session_file
    assert get_chosen_m() == 7
    data = load_session()
    assert data["source"] == "from_m_sweep"
    assert data["chosen_m"] == 7
