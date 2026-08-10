"""Unit tests for pure sweep helpers (do not require Java / JVM)."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from experiments.sweeps import (
    _SWEEP_CATEGORY,
    _new_sweep_dir,
    _summarize,
    fixed_density_L,
    max_allowed_m,
    m_values_brute_to_max,
    parse_number_list,
    resolve_sweep_seed,
)
from ui.session import get_chosen_m, load_session, save_chosen_m, session_path
from ui.menu import _read_free_density_reference
from viz.timing_plots import (
    optimum_m_by_n,
    optimum_m_from_summary,
    should_use_log_scale,
    wraps_mode_label,
)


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


def test_max_allowed_m_enunciado_defaults():
    # L=20, rc=1, r_max=0.26 => need L/M > 1.52 => M_max = floor(20/1.52 - eps) = 13
    assert max_allowed_m(20.0, 1.0) == 13
    assert m_values_brute_to_max(20.0, 1.0) == list(range(1, 14))
    with pytest.raises(ValueError):
        max_allowed_m(1.0, 1.0)


def test_summarize_groups_nan_rho_reps_for_mean_std():
    """NaN rho must not split reps (NaN != NaN); else std is always 0."""
    rows = [
        {
            "n": 20,
            "m": 5,
            "l": 20.0,
            "rc": 1.0,
            "wraps": False,
            "seed": 1,
            "rep": i,
            "algorithm_elapsed_ns": 100.0 * i,
            "density_mode": "free",
            "rho": float("nan"),
        }
        for i in range(1, 6)
    ]
    summary = _summarize(rows)
    assert len(summary) == 1
    assert summary[0]["count"] == 5
    assert summary[0]["mean_elapsed_ns"] == 300.0
    assert summary[0]["std_elapsed_ns"] > 0


def test_fixed_density_L_rejects_non_positive():
    with pytest.raises(ValueError):
        fixed_density_L(0, 1.0)
    with pytest.raises(ValueError):
        fixed_density_L(10, 0.0)


def test_resolve_sweep_seed_preserves_or_generates_concrete_seed():
    assert resolve_sweep_seed(1234) == 1234
    generated = resolve_sweep_seed(None)
    assert isinstance(generated, int)
    assert 0 <= generated < 2_147_483_647


def test_should_use_log_scale_heuristic():
    assert should_use_log_scale([1.0, 2.0, 3.0]) is False
    assert should_use_log_scale([1.0, 10.0]) is False
    assert should_use_log_scale([1.0, 10.0, 100.0]) is True
    assert should_use_log_scale([0.0, -1.0]) is False


def test_wraps_mode_label():
    assert "periódicas" in wraps_mode_label(True).lower()
    assert "paredes" in wraps_mode_label(False).lower()
    assert "periódicas" in wraps_mode_label("true").lower()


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


def test_optimum_m_multi_n_is_per_series(tmp_path: Path):
    csv_path = tmp_path / "timing_summary.csv"
    csv_path.write_text(
        "n,m,l,rc,wraps,mean_elapsed_ns,std_elapsed_ns,count,density_mode,rho\n"
        "100,1,20,1,false,300.0,1.0,3,free,\n"
        "100,5,20,1,false,100.0,2.0,3,free,\n"
        "500,1,20,1,false,900.0,1.0,3,free,\n"
        "500,4,20,1,false,200.0,2.0,3,free,\n"
        "500,8,20,1,false,250.0,1.5,3,free,\n",
        encoding="utf-8",
    )
    assert optimum_m_by_n(csv_path) == {100: 5, 500: 4}
    assert optimum_m_from_summary(csv_path) is None  # ambiguous
    assert optimum_m_from_summary(csv_path, n=500) == 4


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


def test_point_4_2_reference_comes_from_free_density_sweep(tmp_path: Path):
    summary = tmp_path / "timing_summary.csv"
    summary.write_text(
        "n,m,l,rc,wraps,mean_elapsed_ns,std_elapsed_ns,count,density_mode,rho\n"
        "10,7,20,1,false,10,1,100,free,\n"
        "100,7,20,1,false,20,2,100,free,\n"
        "500,7,20,1,false,30,3,100,free,\n",
        encoding="utf-8",
    )
    (tmp_path / "request.json").write_text(
        '{"seed": 12345, "reps": 100, "warmup": 20}\n',
        encoding="utf-8",
    )
    reference = _read_free_density_reference(summary)
    assert reference == {
        "n_values": [10, 100, 500],
        "l": 20.0,
        "m": 7,
        "rc": 1.0,
        "wraps": False,
        "seed": 12345,
        "reps": 100,
        "warmup": 20,
    }
