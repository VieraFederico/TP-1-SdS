"""Subprocess wrapper to invoke the Java CIM implementation.

Owned by Java runner writer. Python does **not** reimplement Cell Index Method.

Critical timing rule
--------------------
Official performance metrics must come from **Java CIM measurement**
(``algorithm_elapsed_ns`` in ``timing.csv``), **not** from Python wall-clock
around ``subprocess``. This module may record ``wall_clock_s`` on
:class:`RunResult` for debugging only; treat it as a non-metric diagnostic.

Artifact resolution order
-------------------------
1. Explicit ``jar_path`` argument
2. Environment variable ``CIM_JAR_PATH``
3. Persisted path from :func:`configure_jar_path`
   (``simulation/outputs/.jar_path``)
4. Conventional JAR paths under ``experiment/`` (discovered if present):

   - ``experiment/target/cim.jar``
   - ``experiment/out/artifacts/cim_jar/cim.jar``
   - ``experiment/out/artifacts/experiment_jar/experiment.jar``
   - ``experiment/out/artifacts/experiment_jar/cim.jar``

5. Classpath fallback (compiled ``Main`` classes), conventional dirs:

   - ``experiment/out``  (``javac -d out``)
   - ``experiment/out/production/experiment``  (IntelliJ inherit-compiler-output)
   - ``experiment/out/production/TP-1-SdS``
   - ``experiment/bin``
   - ``experiment/target/classes``

Ideal CLI (preferred once Java exposes it)::

    java -jar cim.jar run --n N --l L --m M --rc RC --wraps false \\
        --reps R --seed S --output-dir DIR

Legacy mode (current ``Main.java``): only optional ``N`` as ``args[0]``;
``L/M/rc/wraps`` are hardcoded in Java. Python still records ``wraps`` (and
the full request) in ``request.json`` even when Java ignores them.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

__all__ = [
    "CLI_MODE",
    "RunRequest",
    "RunResult",
    "JavaArtifactError",
    "configure_jar_path",
    "resolve_artifact",
    "resolve_java_command",
    "build_cim_command",
    "run_cim",
    "supports_reps",
    "validate_run_request",
    "simulation_root",
    "default_outputs_dir",
]

# Ideal flag CLI is the default (`Main run --n ... --reps ...`).
CLI_MODE = "ideal"


def supports_reps() -> bool:
    """Current Main accepts ``--reps`` and emits one timing row per repetition."""
    return True

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

# bridge/java_runner.py -> parents[1] = simulation/
_SIMULATION_ROOT = Path(__file__).resolve().parents[1]
_REPO_ROOT = _SIMULATION_ROOT.parent
_EXPERIMENT_ROOT = _REPO_ROOT / "experiment"
_DEFAULT_OUTPUTS = _SIMULATION_ROOT / "outputs"
_JAR_PATH_CONFIG = _DEFAULT_OUTPUTS / ".jar_path"


def simulation_root() -> Path:
    return _SIMULATION_ROOT


def default_outputs_dir() -> Path:
    return _DEFAULT_OUTPUTS

# Documented placeholders -- only used when the file/dir actually exists.
_CONVENTIONAL_JAR_RELATIVE: tuple[str, ...] = (
    "experiment/target/cim.jar",
    "experiment/out/artifacts/cim_jar/cim.jar",
    "experiment/out/artifacts/experiment_jar/experiment.jar",
    "experiment/out/artifacts/experiment_jar/cim.jar",
)

_CONVENTIONAL_CLASSPATH_RELATIVE: tuple[str, ...] = (
    "experiment/out",
    "experiment/out/production/experiment",
    "experiment/out/production/TP-1-SdS",
    "experiment/bin",
    "experiment/target/classes",
    "out/production/TP-1-SdS"
)

_LEGACY_OUTPUT_NAME = "output.csv"


class JavaArtifactError(FileNotFoundError):
    """Raised when no runnable JAR or classpath for Main can be resolved."""


@dataclass
class RunRequest:
    """Parameters for a single CIM invocation."""

    n: int
    l: float
    m: int
    rc: float
    wraps: bool
    seed: int | None = None
    reps: int = 1
    warmup: int = 0
    output_dir: Path | None = None


def validate_run_request(request: RunRequest) -> None:
    """Reject non-finite / non-positive geometric parameters early."""
    if not isinstance(request.n, int) or isinstance(request.n, bool) or request.n < 1:
        raise ValueError(f"n must be a positive int, got {request.n!r}")
    if not isinstance(request.m, int) or isinstance(request.m, bool) or request.m < 1:
        raise ValueError(f"m must be a positive int, got {request.m!r}")
    if not isinstance(request.reps, int) or isinstance(request.reps, bool) or request.reps < 1:
        raise ValueError(f"reps must be a positive int, got {request.reps!r}")
    if (
        not isinstance(request.warmup, int)
        or isinstance(request.warmup, bool)
        or request.warmup < 0
    ):
        raise ValueError(f"warmup must be a non-negative int, got {request.warmup!r}")
    if not math.isfinite(request.l) or request.l <= 0:
        raise ValueError(f"l must be a finite positive float, got {request.l!r}")
    if not math.isfinite(request.rc) or request.rc <= 0:
        raise ValueError(f"rc must be a finite positive float, got {request.rc!r}")
    if request.seed is not None and (
        not isinstance(request.seed, int) or isinstance(request.seed, bool)
    ):
        raise ValueError(f"seed must be an int or None, got {request.seed!r}")


@dataclass
class RunResult:
    """Result of invoking the Java CIM subprocess."""

    output_dir: Path
    returncode: int
    stdout: str
    stderr: str
    request: RunRequest
    combined_output: Path | None = None
    particles_csv: Path | None = None
    neighbors_csv: Path | None = None
    timing_csv: Path | None = None
    request_json: Path | None = None
    command: list[str] = field(default_factory=list)
    # Non-metric: Python wall-clock around subprocess (debug only).
    wall_clock_s: float | None = None
    legacy: bool = False


def configure_jar_path(path: Path | str) -> Path:
    """Persist a JAR or classpath root to ``simulation/outputs/.jar_path``.

    Returns the resolved absolute path. The path must exist.
    """
    resolved = Path(path).expanduser().resolve()
    if not resolved.exists():
        raise JavaArtifactError(
            f"Configured Java artifact does not exist: {resolved}"
        )
    _DEFAULT_OUTPUTS.mkdir(parents=True, exist_ok=True)
    _JAR_PATH_CONFIG.write_text(str(resolved) + "\n", encoding="utf-8")
    return resolved


def _read_configured_path() -> Path | None:
    if not _JAR_PATH_CONFIG.is_file():
        return None
    text = _JAR_PATH_CONFIG.read_text(encoding="utf-8").strip()
    if not text:
        return None
    candidate = Path(text).expanduser()
    if not candidate.is_absolute():
        candidate = (_REPO_ROOT / candidate).resolve()
    else:
        candidate = candidate.resolve()
    return candidate if candidate.exists() else None


def _repo_relative(rel: str) -> Path:
    return (_REPO_ROOT / rel).resolve()


def _discover_conventional_jar() -> Path | None:
    for rel in _CONVENTIONAL_JAR_RELATIVE:
        path = _repo_relative(rel)
        if path.is_file():
            return path
    return None


def _discover_conventional_classpath() -> Path | None:
    for rel in _CONVENTIONAL_CLASSPATH_RELATIVE:
        path = _repo_relative(rel)
        if not path.is_dir():
            continue
        # IntelliJ/Maven production roots: Main.class and/or models/ package.
        if (path / "Main.class").is_file() or (path / "models").is_dir():
            return path
    return None


def _normalize_candidate(cand: Path) -> Path:
    expanded = cand.expanduser()
    if expanded.is_absolute():
        return expanded.resolve()
    return (_REPO_ROOT / expanded).resolve()


def _classify_artifact(path: Path) -> tuple[str, Path] | None:
    if path.is_file() and path.suffix.lower() == ".jar":
        return "jar", path
    if path.is_dir():
        return "classpath", path
    if path.is_file():
        # Non-.jar file: still attempt ``java -jar`` if the caller insisted.
        return "jar", path
    return None


def resolve_artifact(
    jar_path: Path | str | None = None,
) -> tuple[str, Path]:
    """Resolve how to launch Java.

    Returns
    -------
    mode :
        ``"jar"`` or ``"classpath"``
    path :
        Absolute path to the JAR file or classpath root directory.
    """
    if jar_path is not None:
        path = _normalize_candidate(Path(jar_path))
        classified = _classify_artifact(path)
        if classified is None:
            raise JavaArtifactError(
                f"Explicit Java artifact does not exist: {path}"
            )
        return classified

    env = os.environ.get("CIM_JAR_PATH")
    if env:
        path = _normalize_candidate(Path(env))
        classified = _classify_artifact(path)
        if classified is None:
            raise JavaArtifactError(f"CIM_JAR_PATH does not exist: {path}")
        return classified

    configured = _read_configured_path()
    if configured is not None:
        classified = _classify_artifact(configured)
        if classified is not None:
            return classified

    found_jar = _discover_conventional_jar()
    if found_jar is not None:
        return "jar", found_jar

    found_cp = _discover_conventional_classpath()
    if found_cp is not None:
        return "classpath", found_cp

    searched = [
        "CIM_JAR_PATH",
        str(_JAR_PATH_CONFIG),
        *[str(_repo_relative(r)) for r in _CONVENTIONAL_JAR_RELATIVE],
        *[str(_repo_relative(r)) for r in _CONVENTIONAL_CLASSPATH_RELATIVE],
    ]
    raise JavaArtifactError(
        "No Java CIM artifact found. Set CIM_JAR_PATH, call "
        "configure_jar_path(...), or build a JAR / compile classes under "
        "experiment/. Searched:\n  - " + "\n  - ".join(searched)
    )


def resolve_java_command(jar_path: Path | str | None = None) -> list[str]:
    """Return the base ``java ...`` prefix (no CIM args).

    JAR mode: ``["java", "-jar", "<jar>"]``
    Classpath fallback: ``["java", "-cp", "<classpath>", "Main"]``
    """
    mode, path = resolve_artifact(jar_path)
    if mode == "jar":
        return ["java", "-jar", str(path)]
    return ["java", "-cp", str(path), "Main"]


def _bool_cli(value: bool) -> str:
    return "true" if value else "false"


def _default_legacy(mode: str) -> bool:
    # Prefer the ideal flag CLI (`Main run --n ... --wraps ...`). Pass
    # legacy=True only for the old `Main [N]` entrypoint.
    _ = mode
    return False


def build_cim_command(
    request: RunRequest,
    *,
    jar_path: Path | str | None = None,
    legacy: bool | None = None,
    output_dir: Path | None = None,
) -> tuple[list[str], bool, str, Path]:
    """Build the full subprocess argv for a CIM run.

    Returns ``(command, legacy_used, mode, artifact_path)``.
    Ideal mode always includes ``--wraps`` explicitly.
    """
    mode, artifact = resolve_artifact(jar_path)
    use_legacy = _default_legacy(mode) if legacy is None else legacy
    base = resolve_java_command(artifact)
    out = output_dir if output_dir is not None else request.output_dir

    if use_legacy:
        # The legacy artifact accepts only an optional positional N.
        command = [*base, str(int(request.n))]
        return command, True, mode, artifact

    if out is None:
        raise ValueError("Ideal CLI requires an output_dir on the request or argument")

    command = [
        *base,
        "run",
        "--n",
        str(int(request.n)),
        "--l",
        str(request.l),
        "--m",
        str(int(request.m)),
        "--rc",
        str(request.rc),
        "--wraps",
        _bool_cli(request.wraps),
        "--reps",
        str(int(request.reps)),
        "--warmup",
        str(int(request.warmup)),
    ]
    if request.seed is not None:
        command.extend(["--seed", str(int(request.seed))])
    command.extend(["--output-dir", str(out)])
    return command, False, mode, artifact


def _new_run_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}_{uuid.uuid4().hex[:8]}"


def _ensure_run_dir(request: RunRequest) -> Path:
    if request.output_dir is not None:
        run_dir = Path(request.output_dir).expanduser()
        # Relative paths are always staged under simulation/outputs/.
        if not run_dir.is_absolute():
            run_dir = (_DEFAULT_OUTPUTS / run_dir).resolve()
        else:
            run_dir = run_dir.resolve()
    else:
        run_dir = (_DEFAULT_OUTPUTS / _new_run_id()).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


def _write_request_json(
    run_dir: Path,
    request: RunRequest,
    *,
    command: Sequence[str],
    legacy: bool,
    mode: str,
    artifact: Path,
    requested_wraps: bool,
    returncode: int | None = None,
    wall_clock_s: float | None = None,
) -> Path:
    # ``wraps`` is the BC mode actually realized by Java for this artifact.
    effective_wraps = False if legacy else request.wraps
    payload: dict[str, Any] = {
        "n": request.n,
        "l": request.l,
        "m": request.m,
        "rc": request.rc,
        "wraps": effective_wraps,
        "requested_wraps": requested_wraps,
        "seed": request.seed,
        "reps": request.reps,
        "warmup": request.warmup,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "command": list(command),
        "legacy": legacy,
        "java_mode": mode,
        "java_artifact": str(artifact),
        "wraps_forwarded_to_java": (not legacy),
        "timing_note": (
            "Use algorithm_elapsed_ns from Java timing.csv as the metric; "
            "wall_clock_s is Python subprocess debug only (non-metric)."
        ),
    }
    if legacy:
        payload["legacy_wraps_note"] = (
            "The legacy Main.java hardcodes nearestNeighbour(..., false). "
            "Periodic BC was requested but not applied."
            if requested_wraps
            else "The legacy Main.java hardcodes nearestNeighbour(..., false)."
        )
    if returncode is not None:
        payload["returncode"] = returncode
    if wall_clock_s is not None:
        payload["wall_clock_s"] = wall_clock_s
        payload["wall_clock_is_metric"] = False

    path = run_dir / "request.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def _empty_outputs() -> dict[str, Path | None]:
    return {
        "combined_output": None,
        "particles_csv": None,
        "neighbors_csv": None,
        "timing_csv": None,
    }


def _collect_outputs(run_dir: Path, cwd: Path) -> dict[str, Path | None]:
    """Copy/locate Java outputs into ``run_dir``.

    Legacy ``Main`` writes ``output.csv`` in the process CWD. Ideal CLI is
    expected to write split CSVs into ``--output-dir`` (``run_dir``).
    """
    found = _empty_outputs()

    # Prefer files already in run_dir; else copy from cwd.
    for name, key in (
        (_LEGACY_OUTPUT_NAME, "combined_output"),
        ("particles.csv", "particles_csv"),
        ("neighbors.csv", "neighbors_csv"),
        ("timing.csv", "timing_csv"),
    ):
        dest = run_dir / name
        if dest.is_file():
            found[key] = dest
            continue
        src = cwd / name
        if src.is_file() and src.resolve() != dest.resolve():
            shutil.copy2(src, dest)
            found[key] = dest

    return found


def _fingerprint(path: Path) -> tuple[int, int] | None:
    if not path.is_file():
        return None
    st = path.stat()
    return (st.st_mtime_ns, st.st_size)


def run_cim(
    request: RunRequest,
    *,
    jar_path: Path | str | None = None,
    legacy: bool | None = None,
    cwd: Path | None = None,
) -> RunResult:
    """Run the Java CIM once and stage outputs under ``simulation/outputs/<run_id>/``.

    Parameters
    ----------
    request :
        CIM parameters. ``request.json`` stores effective ``wraps`` realized by
        Java plus ``requested_wraps``. Ideal CLI also gets ``--wraps``.
    jar_path :
        Optional override (JAR file or classpath directory).
    legacy :
        ``True`` -- pass only ``N`` (current ``Main.java``).
        ``False`` -- ideal flag CLI.
        ``None`` -- auto (legacy until the Java CLI contract lands).
    cwd :
        Subprocess working directory. Defaults to an isolated
        ``<run_dir>/java_cwd`` so legacy ``output.csv`` cannot collide with
        stale files under ``experiment/``.

    Raises
    ------
    JavaArtifactError
        If no JAR/classpath can be resolved.
    ValueError
        If request parameters are invalid.
    """
    validate_run_request(request)
    requested_wraps = bool(request.wraps)
    run_dir = _ensure_run_dir(request)

    command, use_legacy, mode, artifact = build_cim_command(
        request,
        jar_path=jar_path,
        legacy=legacy,
        output_dir=run_dir,
    )

    # Legacy Main always uses walls; keep request metadata honest.
    effective_wraps = False if use_legacy else requested_wraps
    bound = RunRequest(
        n=request.n,
        l=request.l,
        m=request.m,
        rc=request.rc,
        wraps=effective_wraps,
        seed=request.seed,
        reps=request.reps,
        output_dir=run_dir,
    )

    if cwd is not None:
        workdir = Path(cwd)
    elif use_legacy:
        workdir = run_dir / "java_cwd"
    else:
        workdir = _EXPERIMENT_ROOT
    workdir.mkdir(parents=True, exist_ok=True)

    legacy_out = workdir / _LEGACY_OUTPUT_NAME
    pre_legacy_fp = _fingerprint(legacy_out) if use_legacy else None

    # Write request metadata before launch so failed runs still leave a trail.
    req_path = _write_request_json(
        run_dir,
        bound,
        command=command,
        legacy=use_legacy,
        mode=mode,
        artifact=artifact,
        requested_wraps=requested_wraps,
    )

    t0 = time.perf_counter()
    completed = subprocess.run(
        command,
        cwd=str(workdir),
        capture_output=True,
        text=True,
        shell=False,
        check=False,
    )
    wall_clock_s = time.perf_counter() - t0

    outputs = _empty_outputs()
    if completed.returncode == 0:
        stale_legacy = False
        if use_legacy and pre_legacy_fp is not None:
            post_fp = _fingerprint(legacy_out)
            stale_legacy = post_fp == pre_legacy_fp
        if not stale_legacy:
            outputs = _collect_outputs(run_dir, workdir)

    req_path = _write_request_json(
        run_dir,
        bound,
        command=command,
        legacy=use_legacy,
        mode=mode,
        artifact=artifact,
        requested_wraps=requested_wraps,
        returncode=completed.returncode,
        wall_clock_s=wall_clock_s,
    )

    # Also keep a small process log for TUI/debug.
    (run_dir / "process.log").write_text(
        "=== stdout ===\n"
        + (completed.stdout or "")
        + "\n=== stderr ===\n"
        + (completed.stderr or "")
        + f"\n=== returncode ===\n{completed.returncode}\n"
        + f"=== wall_clock_s (non-metric) ===\n{wall_clock_s}\n",
        encoding="utf-8",
    )

    return RunResult(
        output_dir=run_dir,
        returncode=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
        request=bound,
        combined_output=outputs["combined_output"],
        particles_csv=outputs["particles_csv"],
        neighbors_csv=outputs["neighbors_csv"],
        timing_csv=outputs["timing_csv"],
        request_json=req_path,
        command=list(command),
        wall_clock_s=wall_clock_s,
        legacy=use_legacy,
    )
