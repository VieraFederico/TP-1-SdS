"""Questionary interface for the Java-backed CIM companion.

Collects experiment parameters and delegates CIM execution to Java.
Does not derive neighbors or measure CIM time in Python.
"""

from __future__ import annotations

import csv
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, TypeVar

import questionary

from bridge.java_runner import JavaArtifactError, RunRequest, run_cim
from experiments.sweeps import (
    max_allowed_m,
    parse_number_list,
    sweep_m,
    sweep_n,
    sweep_n_fixed_density,
)
from parsing.parse_output import load_run
from ui.session import get_chosen_m, save_chosen_m
from viz.neighbor_view import show_neighbor_view
from viz.timing_plots import optimum_m_by_n, plot_time_vs_m, plot_time_vs_n

T = TypeVar("T")
_OUTPUTS_DIR = Path(__file__).resolve().parents[1] / "outputs"
_CANCELLED = object()


def _fmt_param(value: float | int) -> str:
    if isinstance(value, int) or (isinstance(value, float) and float(value).is_integer()):
        return str(int(value))
    return f"{float(value):g}"


def _neighbor_run_dir(*, n: int, l: float, m: int, rc: float, wraps: bool) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    bc = "wrap" if wraps else "walls"
    name = f"N{_fmt_param(n)}_L{_fmt_param(l)}_M{_fmt_param(m)}_rc{_fmt_param(rc)}_{bc}_{stamp}"
    root = _OUTPUTS_DIR / "neighbor_view"
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    suffix = 0
    while path.exists():
        suffix += 1
        path = root / f"{name}_{suffix}"
    return path


def _ask_value(
    message: str,
    convert: Callable[[str], T],
    *,
    positive: bool = True,
    default: str | None = None,
) -> T | None:
    while True:
        kwargs: dict[str, str] = {}
        if default is not None:
            kwargs["default"] = default
        answer = questionary.text(message, **kwargs).ask()
        if answer is None:
            return None
        try:
            value = convert(answer)
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("must be a finite number")
            if positive and value <= 0:  # type: ignore[operator]
                raise ValueError("must be greater than zero")
            return value
        except (TypeError, ValueError) as exc:
            print(f"Invalid value: {exc}")


def _ask_int(message: str, *, default: str | None = None) -> int | None:
    return _ask_value(message, int, default=default)


def _ask_float(message: str, *, default: str | None = None) -> float | None:
    return _ask_value(message, float, default=default)


def _ask_seed() -> int | None | object:
    answer = questionary.text(
        "Seed (blank = one generated reproducible seed for the whole sweep):",
        default="",
    ).ask()
    if answer is None:
        return _CANCELLED
    if not answer.strip():
        return None
    try:
        return int(answer)
    except ValueError:
        print("Seed must be an integer or blank.")
        return _ask_seed()


def _ask_wraps() -> bool | None:
    choice = questionary.select(
        "Boundary conditions?",
        choices=[
            questionary.Choice("Walls (no periodic boundaries)", value=False),
            questionary.Choice("Periodic boundaries", value=True),
        ],
        default=False,
    ).ask()
    return choice if isinstance(choice, bool) else None


def _ask_reps() -> int | None:
    """Enunciado §3: repeat neighbor search 10, 100, or 1000 times."""
    choice = questionary.select(
        "Repetitions per point (for mean +/- std error bars)?",
        choices=[
            questionary.Choice("10", value=10),
            questionary.Choice("100", value=100),
            questionary.Choice("1000", value=1000),
        ],
        default=10,
    ).ask()
    return choice if isinstance(choice, int) else None


def _ask_number_values(
    label: str,
    *,
    minimum_count: int = 1,
    maximum_count: int | None = None,
    default: str | None = None,
) -> list[int] | None:
    while True:
        kwargs: dict[str, str] = {}
        if default is not None:
            kwargs["default"] = default
        answer = questionary.text(
            f"{label} (comma list or inclusive range start:stop[:step]):",
            **kwargs,
        ).ask()
        if answer is None:
            return None
        try:
            values = [int(value) for value in parse_number_list(answer)]
            if any(value < 1 for value in values):
                raise ValueError("all values must be positive integers")
            if len(values) < minimum_count:
                raise ValueError(f"provide at least {minimum_count} values")
            if maximum_count is not None and len(values) > maximum_count:
                raise ValueError(f"provide at most {maximum_count} values")
            return values
        except ValueError as exc:
            print(f"Invalid list: {exc}")


def _ask_chosen_m() -> int | None:
    saved = get_chosen_m()
    if saved is not None:
        use = questionary.confirm(
            f"Use last optimum M = {saved}?",
            default=True,
        ).ask()
        if use is None:
            return None
        if use:
            return saved
    default = str(saved) if saved is not None else "5"
    return _ask_int("Chosen M (optimum from vary-M study):", default=default)


def _persist_optimum_or_manual_m(directory: Path) -> None:
    summary = directory / "timing_summary.csv"
    try:
        by_n = optimum_m_by_n(summary) if summary.is_file() else {}
    except (OSError, ValueError) as exc:
        print(f"Could not read timing summary for optimum M: {exc}")
        by_n = {}

    optimum: int | None = None
    if not by_n:
        print(
            "Timing unavailable (no finite mean_elapsed_ns).\n"
            "Cannot auto-select optimum M. Enter the M you want for later N sweeps."
        )
        manual = _ask_int("M to use later:", default="5")
        if manual is None:
            return
        path = save_chosen_m(manual, "manual", sweep_dir=directory)
        print(f"Saved chosen M = {manual} -> {path}")
        return

    if len(by_n) == 1:
        only_n, only_m = next(iter(by_n.items()))
        if only_n < 0:
            print(f"Optimum M (lowest mean CIM time): {only_m}")
        else:
            print(f"Optimum M for N={only_n}: {only_m}")
        optimum = only_m
    else:
        print("Per-N optimum M (lowest mean CIM time on each curve):")
        for n_val, m_val in by_n.items():
            print(f"  N={n_val} -> M={m_val}")
        # Prefer the larger N (closer to "highest possible") as default for §4.
        default_n = max(by_n.keys())
        choice = questionary.select(
            "Which N's optimum M should be saved for later N sweeps?",
            choices=[
                questionary.Choice(f"N={n_val} (M={m_val})", value=int(n_val))
                for n_val, m_val in by_n.items()
            ],
            default=default_n,
        ).ask()
        if choice is None:
            return
        optimum = by_n[int(choice)]
        print(f"Using optimum M={optimum} from N={choice}")

    accept = questionary.confirm(
        f"Save M = {optimum} as chosen M for N sweeps?",
        default=True,
    ).ask()
    if accept:
        path = save_chosen_m(optimum, "from_m_sweep", sweep_dir=directory)
        print(f"Saved chosen M = {optimum} -> {path}")
        return
    manual = _ask_int("Enter M to save for later (or Cancel to skip):", default=str(optimum))
    if manual is None:
        return
    path = save_chosen_m(manual, "manual", sweep_dir=directory)
    print(f"Saved chosen M = {manual} -> {path}")


def _single_run() -> None:
    n = _ask_int("N (particle count):", default="10")
    l = _ask_float("L (domain side):", default="20")
    m = _ask_int("M (cells per side):", default="5")
    rc = _ask_float("rc (interaction radius):", default="1")
    wraps = _ask_wraps()
    seed = _ask_seed()
    if None in (n, l, m, rc, wraps) or seed is _CANCELLED:
        return

    assert isinstance(n, int) and isinstance(l, float) and isinstance(m, int)
    assert isinstance(rc, float) and isinstance(wraps, bool)
    out_dir = _neighbor_run_dir(n=n, l=l, m=m, rc=rc, wraps=wraps)
    print(f"Running Java CIM... -> {out_dir}")
    try:
        result = run_cim(
            RunRequest(n=n, l=l, m=m, rc=rc, wraps=wraps, seed=seed, output_dir=out_dir)
        )
    except (JavaArtifactError, OSError, ValueError) as exc:
        print(f"Java launch failed: {exc}")
        return
    if result.returncode != 0:
        print(f"Java failed (exit {result.returncode}).\n{result.stderr.strip()}")
        print(f"Log: {result.output_dir / 'process.log'}")
        return
    source = result.output_dir if result.particles_csv else result.combined_output
    if source is None:
        print(f"Java finished but produced no readable output. See {result.output_dir}")
        return
    try:
        run = load_run(source, wraps=result.request.wraps)
        show_neighbor_view(run)
    except (OSError, ValueError) as exc:
        print(f"Could not open neighbor view: {exc}")


def _run_m_sweep() -> None:
    """Enunciado §3: two N values; M from 1 to max; mean +/- std vs M with error bars."""
    l = _ask_float("Fixed L:", default="20")
    rc = _ask_float("Fixed rc:", default="1")
    if None in (l, rc):
        return
    assert isinstance(l, float) and isinstance(rc, float)

    m_max = max_allowed_m(l, rc)
    print(f"Maximum allowed M for L={_fmt_param(l)}, rc={_fmt_param(rc)}: {m_max}")
    print("(CIM requires L/M > rc + 2*r_max with r_max=0.26; larger M errors out.)")

    n_values = _ask_number_values(
        "Exactly two N values: one intermediate and the highest feasible value established beforehand",
        minimum_count=2,
        maximum_count=2,
    )
    m_default = f"1:{m_max}"
    m_values = _ask_number_values(
        f"M values (default 1..{m_max})",
        default=m_default,
    )
    wraps = _ask_wraps()
    reps = _ask_reps()
    seed = _ask_seed()
    if None in (n_values, m_values, wraps, reps) or seed is _CANCELLED:
        return

    print(
        f"Running M sweep for N={n_values}, M={m_values[0]}..{m_values[-1]} "
        f"({reps} reps/point)..."
    )
    try:
        directory = sweep_m(
            n_values=n_values,
            l=l,
            rc=rc,
            wraps=wraps,
            m_values=m_values,
            reps=reps,
            seed=seed,
        )
        chart = plot_time_vs_m(directory / "timing_summary.csv")
        print(f"Saved sweep under {directory}")
        print(f"PNG figure (mean +/- std whiskers vs M): {chart}")
        _persist_optimum_or_manual_m(directory)
    except (JavaArtifactError, OSError, ValueError, RuntimeError) as exc:
        print(f"Sweep failed: {exc}")


def _run_n_sweep() -> None:
    """Enunciado §4.1: free density, fixed L, optimum M, >=10 N values."""
    l = _ask_float("Fixed L:", default="20")
    rc = _ask_float("Fixed rc:", default="1")
    m = _ask_chosen_m()
    wraps = _ask_wraps()
    values = _ask_number_values(
        "N values (at least 10, from 10 to max feasible)",
        minimum_count=10,
        default="10,20,40,60,80,100,150,200,300,500",
    )
    reps = _ask_reps()
    seed = _ask_seed()
    if None in (l, rc, m, wraps, values, reps) or seed is _CANCELLED:
        return
    print("Running N sweep (free density)...")
    try:
        directory = sweep_n(l=l, rc=rc, m=m, wraps=wraps, n_values=values, reps=reps, seed=seed)
        chart = plot_time_vs_n(directory / "timing_summary.csv")
        print(f"Saved sweep under {directory}")
        print(f"PNG figure (mean +/- std whiskers vs N): {chart}")
        mid = values[len(values) // 2]
        rho_hint = mid / (float(l) ** 2)
        print(
            f"Hint for fixed-density study: intermediate N={mid} at L={_fmt_param(l)} "
            f"gives rho ~= {rho_hint:.6g}"
        )
    except (JavaArtifactError, OSError, ValueError, RuntimeError) as exc:
        print(f"Sweep failed: {exc}")


def _run_fixed_density_sweep() -> None:
    """Point 4.2: derive a fixed density from an actual intermediate point of 4.1."""
    overlay = _choose_summary_csv(
        "Select the point 4.1 free-density summary to use as reference"
    )
    if overlay is None:
        return
    try:
        reference = _read_free_density_reference(overlay)
    except (OSError, ValueError) as exc:
        print(f"Could not use that point 4.1 summary: {exc}")
        return

    available_n = reference["n_values"]
    assert isinstance(available_n, list)
    intermediate_choices = available_n[1:-1] if len(available_n) >= 3 else available_n
    reference_n = questionary.select(
        "Choose the intermediate N whose density will remain constant:",
        choices=[questionary.Choice(f"N={n}", value=n) for n in intermediate_choices],
        default=intermediate_choices[len(intermediate_choices) // 2],
    ).ask()
    if reference_n is None:
        return

    l_reference = float(reference["l"])
    rho = int(reference_n) / (l_reference * l_reference)
    default_values = [n for n in available_n if n >= int(reference_n)]
    values = _ask_number_values(
        f"Increasing N values from N={reference_n}; L=sqrt(N/rho), rho={rho:.6g}",
        minimum_count=2,
        default=",".join(str(n) for n in default_values),
    )
    if values is None:
        return

    m = int(reference["m"])
    rc = float(reference["rc"])
    wraps = bool(reference["wraps"])
    reps = int(reference["reps"])
    warmup = int(reference["warmup"])
    seed_value = reference["seed"]
    seed = int(seed_value) if seed_value is not None else None
    print(
        "Running fixed-density sweep from point 4.1: "
        f"N_ref={reference_n}, L_ref={l_reference:g}, rho={rho:.6g}, "
        f"M={m}, rc={rc:g}, seed={seed}, wraps={wraps}, reps={reps}"
    )
    try:
        directory = sweep_n_fixed_density(
            rho=rho,
            rc=rc,
            m=m,
            wraps=wraps,
            n_values=values,
            reps=reps,
            seed=seed,
            warmup=warmup,
        )
        chart = plot_time_vs_n(directory / "timing_summary.csv", overlay_csv=overlay)
        print(f"Saved sweep under {directory}")
        print(f"PNG figure (free vs fixed density): {chart}")
    except (JavaArtifactError, OSError, ValueError, RuntimeError) as exc:
        print(f"Sweep failed: {exc}")


def _choose_summary_csv(message: str) -> Path | None:
    choices = sorted(
        (_OUTPUTS_DIR / "sweep_vary_n").glob("**/timing_summary.csv"),
        reverse=True,
    )
    if not choices:
        print("No existing timing summaries found. Run the free-density N sweep first.")
        return None
    selected = questionary.select(message, choices=[str(path) for path in choices]).ask()
    return Path(selected) if selected else None


def _read_free_density_reference(summary_csv: Path) -> dict[str, object]:
    """Read controlled point-4.1 parameters so point 4.2 changes only N and L."""
    with Path(summary_csv).open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise ValueError("the timing summary is empty")

    modes = {str(row.get("density_mode", "free")).strip().lower() for row in rows}
    if modes != {"free"}:
        raise ValueError("point 4.2 must reference a free-density point 4.1 sweep")

    def unique_float(column: str) -> float:
        values = {float(row[column]) for row in rows if row.get(column) not in (None, "")}
        if len(values) != 1:
            raise ValueError(f"expected one fixed {column}, got {sorted(values)}")
        return next(iter(values))

    wraps_values = {
        str(row.get("wraps", "")).strip().lower() in {"true", "1", "yes"}
        for row in rows
    }
    if len(wraps_values) != 1:
        raise ValueError("the point 4.1 sweep mixes boundary conditions")

    request_path = Path(summary_csv).parent / "request.json"
    metadata: dict[str, object] = {}
    if request_path.is_file():
        loaded = json.loads(request_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            metadata = loaded

    n_values = sorted({int(float(row["n"])) for row in rows})
    if len(n_values) < 3:
        raise ValueError("point 4.1 needs at least three N values")
    seed_value = metadata.get("seed")
    seed = int(seed_value) if seed_value is not None else None
    reps = int(metadata.get("reps", rows[0].get("count", 10)))
    warmup = int(metadata.get("warmup", 20))
    return {
        "n_values": n_values,
        "l": unique_float("l"),
        "m": int(unique_float("m")),
        "rc": unique_float("rc"),
        "wraps": next(iter(wraps_values)),
        "seed": seed,
        "reps": reps,
        "warmup": warmup,
    }


def main() -> int:
    """Run the interactive menu. Ctrl-C and prompt cancellation exit cleanly."""
    actions = {
        "Interactive neighbor view": _single_run,
        "Timing vs M (two N values)": _run_m_sweep,
        "Timing vs N (free density)": _run_n_sweep,
        "Timing vs N (fixed density + overlay)": _run_fixed_density_sweep,
    }
    try:
        while True:
            choice = questionary.select("CIM companion", choices=[*actions, "Exit"]).ask()
            if choice in (None, "Exit"):
                return 0
            actions[choice]()
    except KeyboardInterrupt:
        print("\nGoodbye.")
        return 0
