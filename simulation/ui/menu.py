"""Questionary interface for the Java-backed CIM companion.

The interface only collects experiment parameters and delegates CIM execution
to Java.  In particular, it never derives neighbors or measures CIM time in
Python.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, TypeVar

import questionary

from bridge.java_runner import JavaArtifactError, RunRequest, configure_jar_path, run_cim
from experiments.sweeps import parse_number_list, sweep_m, sweep_n, sweep_n_fixed_density
from parsing.parse_output import load_run
from ui.session import get_chosen_m, save_chosen_m
from viz.neighbor_view import show_neighbor_view
from viz.timing_plots import optimum_m_from_summary, plot_time_vs_m, plot_time_vs_n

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
    """Prompt until conversion succeeds, returning None when the user cancels."""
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
    """Return a seed, None for random, or a private cancellation sentinel."""
    answer = questionary.text("Seed (leave blank for random):", default="").ask()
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


def _ask_number_values(
    label: str,
    *,
    minimum_count: int = 1,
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
            return values
        except ValueError as exc:
            print(f"Invalid list: {exc}")


def _ask_chosen_m() -> int | None:
    """Ask for M, offering the last optimum/chosen value when available."""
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
    return _ask_int("Chosen M:", default=default)


def _persist_optimum_or_manual_m(directory: Path) -> None:
    """After an M sweep: save optimum M from timing, or ask the user to enter one."""
    summary = directory / "timing_summary.csv"
    try:
        optimum = optimum_m_from_summary(summary) if summary.is_file() else None
    except (OSError, ValueError) as exc:
        print(f"Could not read timing summary for optimum M: {exc}")
        optimum = None

    if optimum is not None:
        print(f"Optimum M (lowest mean CIM time): {optimum}")
        accept = questionary.confirm(
            f"Save M = {optimum} as chosen M for later sweeps?",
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
        return

    print(
        "Timing unavailable (no finite mean_elapsed_ns -- legacy Main or missing timing.csv).\n"
        "Cannot auto-select optimum M. Enter the M you want to use in later sweeps."
    )
    manual = _ask_int("M to use later:", default="5")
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
    if result.legacy and wraps:
        print(
            "Note: current Java Main ignores periodic boundaries and always uses walls. "
            "The viewer will label walls."
        )
    source = result.output_dir if result.particles_csv else result.combined_output
    if source is None:
        print(f"Java finished but produced no readable output. See {result.output_dir}")
        return
    try:
        # Prefer Java-effective wraps from request.json / result.request.
        run = load_run(source, wraps=result.request.wraps)
        show_neighbor_view(run)
    except (OSError, ValueError) as exc:
        print(f"Could not open neighbor view: {exc}")


def _run_m_sweep() -> None:
    n = _ask_int("Fixed N:", default="100")
    l = _ask_float("Fixed L:", default="20")
    rc = _ask_float("Fixed rc:", default="1")
    wraps = _ask_wraps()
    values = _ask_number_values("M values", default="1,2,4,5,8,10")
    reps = _ask_int("Java repetitions per point:", default="10")
    seed = _ask_seed()
    if None in (n, l, rc, wraps, values, reps) or seed is _CANCELLED:
        return
    if wraps:
        print(
            "Note: if Java is still on legacy Main, periodic boundaries are ignored "
            "(walls only) until --wraps is wired."
        )
    print("Running M sweep...")
    try:
        directory = sweep_m(n=n, l=l, rc=rc, wraps=wraps, m_values=values, reps=reps, seed=seed)
        chart = plot_time_vs_m(directory / "timing_summary.csv")
        print(f"Saved sweep and chart under {directory}; chart: {chart.name}")
        _persist_optimum_or_manual_m(directory)
    except (JavaArtifactError, OSError, ValueError, RuntimeError) as exc:
        print(f"Sweep failed: {exc}")


def _run_n_sweep() -> None:
    l = _ask_float("Fixed L:", default="20")
    rc = _ask_float("Fixed rc:", default="1")
    m = _ask_chosen_m()
    wraps = _ask_wraps()
    values = _ask_number_values(
        "N values (at least 10)",
        minimum_count=10,
        default="10,20,40,60,80,100,150,200,300,500",
    )
    reps = _ask_int("Java repetitions per point:", default="10")
    seed = _ask_seed()
    if None in (l, rc, m, wraps, values, reps) or seed is _CANCELLED:
        return
    if wraps:
        print(
            "Note: if Java is still on legacy Main, periodic boundaries are ignored "
            "(walls only) until --wraps is wired."
        )
    print("Running N sweep...")
    try:
        directory = sweep_n(l=l, rc=rc, m=m, wraps=wraps, n_values=values, reps=reps, seed=seed)
        chart = plot_time_vs_n(directory / "timing_summary.csv")
        print(f"Saved sweep and chart under {directory}; chart: {chart.name}")
    except (JavaArtifactError, OSError, ValueError, RuntimeError) as exc:
        print(f"Sweep failed: {exc}")


def _run_fixed_density_sweep() -> None:
    rho = _ask_float("Density rho:", default="1")
    rc = _ask_float("Fixed rc:", default="1")
    m = _ask_chosen_m()
    wraps = _ask_wraps()
    values = _ask_number_values(
        "N values (at least 10)",
        minimum_count=10,
        default="10,20,40,60,80,100,150,200,300,500",
    )
    reps = _ask_int("Java repetitions per point:", default="10")
    seed = _ask_seed()
    if None in (rho, rc, m, wraps, values, reps) or seed is _CANCELLED:
        return
    if wraps:
        print(
            "Note: if Java is still on legacy Main, periodic boundaries are ignored "
            "(walls only) until --wraps is wired."
        )
    print("Running N sweep at fixed density...")
    try:
        directory = sweep_n_fixed_density(
            rho=rho, rc=rc, m=m, wraps=wraps, n_values=values, reps=reps, seed=seed
        )
        overlay = _choose_summary_csv(
            "Optional free-density timing summary to overlay (Cancel skips)"
        )
        chart = plot_time_vs_n(directory / "timing_summary.csv", overlay_csv=overlay)
        print(f"Saved sweep and chart under {directory}; chart: {chart.name}")
    except (JavaArtifactError, OSError, ValueError, RuntimeError) as exc:
        print(f"Sweep failed: {exc}")


def _choose_summary_csv(message: str) -> Path | None:
    choices = sorted(_OUTPUTS_DIR.glob("**/timing_summary.csv"), reverse=True)
    if not choices:
        print("No existing timing summaries found.")
        return None
    selected = questionary.select(message, choices=[str(path) for path in choices]).ask()
    return Path(selected) if selected else None


def _configure_java() -> None:
    path = questionary.text("Path to CIM JAR or compiled classpath directory:", default="").ask()
    if not path:
        return
    try:
        print(f"Configured: {configure_jar_path(path)}")
    except JavaArtifactError as exc:
        print(exc)


def _is_neighbor_run_dir(path: Path) -> bool:
    if not path.is_dir():
        return False
    markers = (
        "particles.csv",
        "neighbors.csv",
        "output.csv",
        "neighbor_view.html",
        "request.json",
    )
    return any((path / name).is_file() for name in markers)


def _open_existing() -> None:
    if not _OUTPUTS_DIR.exists():
        print("No output directories found.")
        return
    # Prefer clear neighbor_view runs; also allow legacy flat uuid dirs.
    candidates: list[Path] = []
    neighbor_root = _OUTPUTS_DIR / "neighbor_view"
    if neighbor_root.is_dir():
        candidates.extend(sorted([p for p in neighbor_root.iterdir() if _is_neighbor_run_dir(p)], reverse=True))
    candidates.extend(
        sorted(
            [
                p
                for p in _OUTPUTS_DIR.iterdir()
                if p.is_dir() and p.name != "neighbor_view" and _is_neighbor_run_dir(p)
            ],
            reverse=True,
        )
    )
    # De-dupe while preserving order
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in candidates:
        key = path.resolve()
        if key in seen:
            continue
        seen.add(key)
        unique.append(path)
    if not unique:
        print("No neighbor-run output directories found.")
        return
    selected = questionary.select(
        "Open output directory:", choices=[str(path) for path in unique]
    ).ask()
    if not selected:
        return
    try:
        show_neighbor_view(load_run(Path(selected)))
    except ValueError as exc:
        print(f"Cannot open as a neighbor run: {exc}")


def main() -> int:
    """Run the interactive menu. Ctrl-C and prompt cancellation exit cleanly."""
    actions = {
        "Interactive neighbor view": _single_run,
        "Timing sweep: vary M": _run_m_sweep,
        "Timing sweep: vary N (free density)": _run_n_sweep,
        "Timing sweep: N at fixed density": _run_fixed_density_sweep,
        "Configure Java JAR / classpath": _configure_java,
        "Open an existing output": _open_existing,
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
