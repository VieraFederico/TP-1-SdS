"""Parameter sweeps over Java CIM runs (orchestration only; no CIM in Python).

Timing metric is Java ``algorithm_elapsed_ns`` from ``timing.csv``. Python
subprocess wall-clock is never treated as the CIM performance metric.

Legacy artifact limitation
--------------------------
An old ``Main`` artifact may accept only optional ``N``, hardcode ``L/M/rc``,
force ``wraps=false``, and omit ``timing.csv`` / ``--reps``. For that CLI:

- Sweeps still call ``java_runner.run_cim`` once per parameter point (prefer
  passing ``reps`` so one JVM can loop when the ideal CLI lands).
- If ``algorithm_elapsed_ns`` is absent, raw/summary CSVs store NaN and a
  warning is emitted -- do not substitute Python wall-clock.
"""

from __future__ import annotations

import csv
import json
import math
import secrets
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Literal, Sequence

from bridge import java_runner

DensityMode = Literal["free", "fixed"]

_RAW_FIELDS = [
    "n",
    "m",
    "l",
    "rc",
    "wraps",
    "seed",
    "rep",
    "algorithm_elapsed_ns",
    "density_mode",
    "rho",
]

_SUMMARY_FIELDS = [
    "n",
    "m",
    "l",
    "rc",
    "wraps",
    "mean_elapsed_ns",
    "std_elapsed_ns",
    "count",
    "density_mode",
    "rho",
]


def _simulation_root() -> Path:
    """``simulation/`` project root."""
    return Path(__file__).resolve().parents[1]


def default_outputs_dir() -> Path:
    return _simulation_root() / "outputs"


def parse_number_list(text: str) -> list[float]:
    """Parse comma lists and ``start:stop[:step]`` ranges (inclusive).

    Examples:
        ``\"1,2,3\"`` -> ``[1.0, 2.0, 3.0]``
        ``\"1:5\"`` -> ``[1.0, 2.0, 3.0, 4.0, 5.0]``
        ``\"1:10:2\"`` -> ``[1.0, 3.0, 5.0, 7.0, 9.0]``  (start:stop:step)
    """
    if text is None:
        raise ValueError("number list text is required")
    s = str(text).strip()
    if not s:
        raise ValueError("number list is empty")

    parts = [p.strip() for p in s.split(",") if p.strip()]
    if not parts:
        raise ValueError("number list is empty")

    values: list[float] = []
    for part in parts:
        if ":" in part:
            values.extend(_parse_range_token(part))
        else:
            values.append(float(part))
    return values


def _parse_range_token(token: str) -> list[float]:
    bits = [b.strip() for b in token.split(":")]
    if len(bits) not in (2, 3):
        raise ValueError(f"invalid range {token!r}; use start:stop or start:stop:step")
    start = float(bits[0])
    stop = float(bits[1])
    step = float(bits[2]) if len(bits) == 3 else 1.0
    if step == 0:
        raise ValueError(f"range step cannot be zero: {token!r}")
    if (stop - start) * step < 0:
        raise ValueError(f"range step moves away from stop: {token!r}")

    # Inclusive endpoint with float-safe termination.
    out: list[float] = []
    x = start
    # Cap iterations to avoid runaway float loops.
    for _ in range(1_000_000):
        if step > 0 and x > stop + abs(step) * 1e-9:
            break
        if step < 0 and x < stop - abs(step) * 1e-9:
            break
        out.append(float(x))
        x += step
    else:
        raise ValueError(f"range too large: {token!r}")
    if not out:
        raise ValueError(f"range produced no values: {token!r}")
    return out


# Java particle radii are U[0.23, 0.26]; CIM requires L/M > rc + 2*r_max.
R_MAX_DEFAULT = 0.26
DEFAULT_WARMUP = 20


def resolve_sweep_seed(seed: int | None) -> int:
    """Return one concrete seed so every point in a sweep uses controlled input."""
    if seed is not None:
        return int(seed)
    return secrets.randbelow(2_147_483_647)


def fixed_density_L(n: int, rho: float) -> float:
    """Domain side length for fixed density: ``L = sqrt(N / rho)``."""
    if n <= 0:
        raise ValueError(f"n must be positive, got {n}")
    if rho <= 0:
        raise ValueError(f"rho must be positive, got {rho}")
    return math.sqrt(n / rho)


def max_allowed_m(l: float, rc: float, r_max: float = R_MAX_DEFAULT) -> int:
    """Largest M with ``L/M > rc + 2*r_max`` (enunciado / Java CIM constraint)."""
    if l <= 0 or rc <= 0 or r_max < 0:
        raise ValueError("l, rc must be positive; r_max must be non-negative")
    min_cell = rc + 2.0 * r_max
    # Need L/M > min_cell => M < L/min_cell
    m = int(math.floor(l / min_cell - 1e-12))
    if m < 1:
        raise ValueError(
            f"no valid M: L={l} must be greater than rc+2*r_max={min_cell}"
        )
    return m


def m_values_brute_to_max(l: float, rc: float, r_max: float = R_MAX_DEFAULT) -> list[int]:
    """M = 1, 2, ..., M_max (brute force through maximum allowed)."""
    m_max = max_allowed_m(l, rc, r_max)
    return list(range(1, m_max + 1))


def _as_bool_wraps(wraps: bool | str | int) -> bool:
    if isinstance(wraps, bool):
        return wraps
    if isinstance(wraps, (int, float)):
        return bool(wraps)
    s = str(wraps).strip().lower()
    if s in ("1", "true", "yes", "periodic", "wrap"):
        return True
    if s in ("0", "false", "no", "walls", "nowrap", "no-wrap"):
        return False
    raise ValueError(f"cannot interpret wraps={wraps!r}")


_SWEEP_CATEGORY = {
    "m": "sweep_vary_m",
    "n": "sweep_vary_n",
    "n_fixed_density": "sweep_fixed_density",
}


def _fmt_param(value: float | int) -> str:
    if isinstance(value, bool):
        return str(int(value))
    if isinstance(value, int) or (isinstance(value, float) and float(value).is_integer()):
        return str(int(value))
    return f"{float(value):g}"


def _bc_tag(wraps: bool) -> str:
    return "wrap" if wraps else "walls"


def _new_sweep_dir(
    kind: str,
    outputs_root: Path | None = None,
    *,
    clear_name: str | None = None,
) -> Path:
    """Create ``outputs/<category>/<clear_name>_<timestamp>/`` for a sweep."""
    root = Path(outputs_root) if outputs_root is not None else default_outputs_dir()
    category = _SWEEP_CATEGORY.get(kind, f"sweep_{kind}")
    category_dir = root / category
    category_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    base = clear_name.strip().replace(" ", "_") if clear_name else kind
    path = category_dir / f"{base}_{stamp}"
    # Avoid collisions if two sweeps start in the same second.
    suffix = 0
    while path.exists():
        suffix += 1
        path = category_dir / f"{base}_{stamp}_{suffix}"
    path.mkdir(parents=True, exist_ok=False)
    (path / "runs").mkdir()
    return path


def _cli_assumes_internal_reps() -> bool:
    """Prefer one JVM with ``--reps`` when java_runner advertises ideal CLI."""
    mode = getattr(java_runner, "CLI_MODE", None)
    if mode == "legacy":
        return False
    if mode == "ideal":
        return True
    fn = getattr(java_runner, "supports_reps", None)
    if callable(fn):
        try:
            return bool(fn())
        except Exception:
            return True
    # Default to internal reps -- Main now supports --reps + timing.csv.
    return True


def _build_run_request(
    *,
    n: int,
    l: float,
    m: int,
    rc: float,
    wraps: bool,
    seed: int | None,
    reps: int,
    warmup: int,
    output_dir: Path,
) -> Any:
    RunRequest = getattr(java_runner, "RunRequest", None)
    kwargs = dict(
        n=int(n),
        l=float(l),
        m=int(m),
        rc=float(rc),
        wraps=bool(wraps),
        seed=seed,
        reps=int(reps),
        warmup=int(warmup),
        output_dir=Path(output_dir),
    )
    if RunRequest is not None:
        try:
            return RunRequest(**kwargs)
        except TypeError:
            # Older/partial dataclass without some fields.
            return RunRequest(
                **{k: v for k, v in kwargs.items() if k in getattr(RunRequest, "__dataclass_fields__", kwargs)}
            )
    # Duck-typed fallback until Writer #4 lands the dataclass.
    from types import SimpleNamespace

    return SimpleNamespace(**kwargs)


def _timing_csv_path(result: Any, run_dir: Path) -> Path | None:
    for attr in ("timing_csv", "timing_path"):
        p = getattr(result, attr, None)
        if p is not None and Path(p).is_file():
            return Path(p)
    candidate = Path(getattr(result, "output_dir", run_dir)) / "timing.csv"
    if candidate.is_file():
        return candidate
    alt = run_dir / "timing.csv"
    return alt if alt.is_file() else None


def _parse_timing_csv(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            return rows
        for raw in reader:
            if not raw:
                continue
            try:
                elapsed_raw = raw.get("algorithm_elapsed_ns", "")
                elapsed = float(elapsed_raw) if elapsed_raw not in ("", None) else float("nan")
            except (TypeError, ValueError):
                elapsed = float("nan")
            wraps_val = raw.get("wraps", "")
            try:
                wraps_bool = _as_bool_wraps(wraps_val) if wraps_val != "" else None
            except ValueError:
                wraps_bool = None
            rows.append(
                {
                    "n": int(float(raw["n"])) if raw.get("n") not in (None, "") else None,
                    "m": int(float(raw["m"])) if raw.get("m") not in (None, "") else None,
                    "l": float(raw["l"]) if raw.get("l") not in (None, "") else None,
                    "rc": float(raw["rc"]) if raw.get("rc") not in (None, "") else None,
                    "wraps": wraps_bool,
                    "seed": int(float(raw["seed"])) if raw.get("seed") not in (None, "") else None,
                    "rep": int(float(raw["rep"])) if raw.get("rep") not in (None, "") else None,
                    "algorithm_elapsed_ns": elapsed,
                }
            )
    return rows


def _nan_timing_rows(
    *,
    n: int,
    m: int,
    l: float,
    rc: float,
    wraps: bool,
    seed: int | None,
    reps: int,
    density_mode: DensityMode,
    rho: float | None,
) -> list[dict[str, Any]]:
    # Legacy: one JVM call per param; still emit `reps` placeholder rows as NaN
    # so summary count/shape stays predictable for the TUI.
    return [
        {
            "n": int(n),
            "m": int(m),
            "l": float(l),
            "rc": float(rc),
            "wraps": bool(wraps),
            "seed": seed,
            "rep": r,
            "algorithm_elapsed_ns": float("nan"),
            "density_mode": density_mode,
            "rho": rho if rho is not None else float("nan"),
        }
        for r in range(1, int(reps) + 1)
    ]


def _collect_rows_from_run(
    result: Any,
    *,
    n: int,
    m: int,
    l: float,
    rc: float,
    wraps: bool,
    seed: int | None,
    reps: int,
    density_mode: DensityMode,
    rho: float | None,
    run_dir: Path,
) -> tuple[list[dict[str, Any]], bool]:
    """Return (rows, used_java_timing)."""
    timing_path = _timing_csv_path(result, run_dir)
    if timing_path is None:
        warnings.warn(
            f"No timing.csv under {run_dir}; algorithm_elapsed_ns set to NaN "
            "(legacy Main has no CIM timing export). "
            "Python wall-clock is NOT used as the CIM timing metric.",
            UserWarning,
            stacklevel=3,
        )
        return (
            _nan_timing_rows(
                n=n, m=m, l=l, rc=rc, wraps=wraps, seed=seed, reps=reps,
                density_mode=density_mode, rho=rho,
            ),
            False,
        )

    parsed = _parse_timing_csv(timing_path)
    if not parsed:
        warnings.warn(
            f"Empty timing.csv at {timing_path}; writing NaN timings.",
            UserWarning,
            stacklevel=3,
        )
        return (
            _nan_timing_rows(
                n=n, m=m, l=l, rc=rc, wraps=wraps, seed=seed, reps=reps,
                density_mode=density_mode, rho=rho,
            ),
            False,
        )

    rows: list[dict[str, Any]] = []
    for i, item in enumerate(parsed, start=1):
        elapsed = item.get("algorithm_elapsed_ns", float("nan"))
        if elapsed is None or (isinstance(elapsed, float) and math.isnan(elapsed)):
            # Present file but missing metric -- still NaN, never wall-clock.
            elapsed = float("nan")
        rows.append(
            {
                "n": int(item["n"] if item.get("n") is not None else n),
                "m": int(item["m"] if item.get("m") is not None else m),
                "l": float(item["l"] if item.get("l") is not None else l),
                "rc": float(item["rc"] if item.get("rc") is not None else rc),
                "wraps": bool(item["wraps"] if item.get("wraps") is not None else wraps),
                "seed": item.get("seed", seed),
                "rep": int(item["rep"] if item.get("rep") is not None else i),
                "algorithm_elapsed_ns": float(elapsed),
                "density_mode": density_mode,
                "rho": rho if rho is not None else float("nan"),
            }
        )
    return rows, True


def _run_one_param(
    *,
    n: int,
    l: float,
    m: int,
    rc: float,
    wraps: bool,
    seed: int | None,
    reps: int,
    warmup: int,
    jar_path: Path | None,
    run_dir: Path,
    density_mode: DensityMode,
    rho: float | None,
    use_internal_reps: bool,
) -> tuple[list[dict[str, Any]], bool]:
    """Run one parameter point with ``reps`` timed samples for mean +/- std.

    Returns ``(rows, effective_wraps)``. ``effective_wraps`` is what Java actually
    applied (always ``False`` for legacy Main).
    """
    run_dir.mkdir(parents=True, exist_ok=True)
    run_kwargs: dict[str, Any] = {}
    if jar_path is not None:
        run_kwargs["jar_path"] = Path(jar_path)

    def _invoke(out: Path, call_reps: int) -> tuple[Any, list[dict[str, Any]], bool]:
        request = _build_run_request(
            n=n,
            l=l,
            m=m,
            rc=rc,
            wraps=wraps,
            seed=seed,
            reps=call_reps,
            warmup=warmup,
            output_dir=out,
        )
        result = java_runner.run_cim(request, **run_kwargs)
        if result.returncode != 0:
            log_path = result.output_dir / "process.log"
            stderr = (result.stderr or "").strip()
            raise RuntimeError(
                f"Java CIM failed for n={n}, m={m}, l={l}, rc={rc}, wraps={wraps} "
                f"(exit {result.returncode}). stderr: {stderr or '(empty)'}. "
                f"See {log_path}"
            )
        effective = False if result.legacy else wraps
        if result.legacy and wraps:
            warnings.warn(
                "Legacy Main hardcodes wraps=false; sweep rows record walls, not Periodic.",
                UserWarning,
                stacklevel=3,
            )
        collected, _ok = _collect_rows_from_run(
            result,
            n=n, m=m, l=l, rc=rc, wraps=effective, seed=seed, reps=call_reps,
            density_mode=density_mode, rho=rho, run_dir=out,
        )
        return result, collected, effective

    # Prefer one JVM with --reps (ideal Main). Otherwise launch once per rep so
    # mean +/- std error bars are real, not std=0 from a single sample.
    if use_internal_reps or reps <= 1:
        _result, rows, effective_wraps = _invoke(run_dir, reps if use_internal_reps else 1)
        if (
            not use_internal_reps
            and reps > 1
            and all(not math.isfinite(float(r["algorithm_elapsed_ns"])) for r in rows)
        ):
            rows = _nan_timing_rows(
                n=n, m=m, l=l, rc=rc, wraps=effective_wraps, seed=seed, reps=reps,
                density_mode=density_mode, rho=rho,
            )
        return rows, effective_wraps

    all_rows: list[dict[str, Any]] = []
    effective_wraps = wraps
    for rep_i in range(1, int(reps) + 1):
        sub = run_dir / f"rep_{rep_i}"
        _result, rows, effective_wraps = _invoke(sub, 1)
        if not rows:
            rows = _nan_timing_rows(
                n=n, m=m, l=l, rc=rc, wraps=effective_wraps, seed=seed, reps=1,
                density_mode=density_mode, rho=rho,
            )
        for row in rows:
            row["rep"] = rep_i
            all_rows.append(row)
    return all_rows, effective_wraps


def _mean_std(values: Sequence[float]) -> tuple[float, float, int]:
    finite = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    count = len(finite)
    if count == 0:
        return float("nan"), float("nan"), 0
    mean = sum(finite) / count
    if count == 1:
        return mean, 0.0, count
    var = sum((v - mean) ** 2 for v in finite) / (count - 1)  # sample std
    return mean, math.sqrt(var), count


def _rho_key(rho: Any) -> float | None:
    """Stable group key for rho -- NaN must not split groups (NaN != NaN)."""
    if rho is None:
        return None
    try:
        value = float(rho)
    except (TypeError, ValueError):
        return None
    if math.isnan(value):
        return None
    return value


def _summarize(raw_rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for row in raw_rows:
        key = (
            int(row["n"]),
            int(row["m"]),
            float(row["l"]),
            float(row["rc"]),
            bool(row["wraps"]),
            row.get("density_mode", "free"),
            _rho_key(row.get("rho")),
        )
        groups.setdefault(key, []).append(row)

    summary: list[dict[str, Any]] = []
    for (n, m, l, rc, wraps, density_mode, rho), group in sorted(
        groups.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2])
    ):
        mean, std, count = _mean_std([g["algorithm_elapsed_ns"] for g in group])
        summary.append(
            {
                "n": n,
                "m": m,
                "l": l,
                "rc": rc,
                "wraps": wraps,
                "mean_elapsed_ns": mean,
                "std_elapsed_ns": std,
                "count": count,
                "density_mode": density_mode,
                "rho": float("nan") if rho is None else rho,
            }
        )
    return summary


def _write_csv(path: Path, fieldnames: list[str], rows: Sequence[dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            out = dict(row)
            # Stable CSV booleans / NaN
            if "wraps" in out:
                out["wraps"] = "true" if bool(out["wraps"]) else "false"
            for key in ("algorithm_elapsed_ns", "mean_elapsed_ns", "std_elapsed_ns", "rho", "l", "rc"):
                if key in out and isinstance(out[key], float) and math.isnan(out[key]):
                    out[key] = ""
            writer.writerow(out)


def _write_request_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")


def _finalize_sweep(
    sweep_dir: Path,
    *,
    request_payload: dict[str, Any],
    raw_rows: list[dict[str, Any]],
) -> Path:
    summary = _summarize(raw_rows)
    _write_csv(sweep_dir / "raw_timings.csv", _RAW_FIELDS, raw_rows)
    _write_csv(sweep_dir / "timing_summary.csv", _SUMMARY_FIELDS, summary)
    request_payload = dict(request_payload)
    request_payload["output_dir"] = str(sweep_dir)
    request_payload["raw_timings_csv"] = str(sweep_dir / "raw_timings.csv")
    request_payload["timing_summary_csv"] = str(sweep_dir / "timing_summary.csv")
    valid = sum(
        1
        for r in raw_rows
        if isinstance(r.get("algorithm_elapsed_ns"), (int, float))
        and math.isfinite(float(r["algorithm_elapsed_ns"]))
    )
    request_payload["java_timing_samples"] = valid
    request_payload["legacy_timing_missing"] = valid == 0
    expected_reps = int(request_payload.get("reps") or 1)
    short = [row for row in summary if int(row.get("count") or 0) < expected_reps]
    if short and valid > 0:
        warnings.warn(
            f"{len(short)} summary row(s) have count < requested reps={expected_reps}; "
            "error bars may be unreliable. Check Java --reps / timing.csv.",
            UserWarning,
            stacklevel=2,
        )
        request_payload["reps_mismatch"] = True
    if valid == 0:
        request_payload["timing_caveat"] = (
            "algorithm_elapsed_ns missing from Java outputs (legacy Main). "
            "Values written as NaN; Python wall-clock was not used."
        )
    _write_request_json(sweep_dir / "request.json", request_payload)
    return sweep_dir


def sweep_m(
    *,
    n: int | None = None,
    n_values: Sequence[int | float] | None = None,
    l: float,
    rc: float,
    wraps: bool,
    m_values: Sequence[int | float],
    reps: int,
    seed: int | None = None,
    warmup: int = DEFAULT_WARMUP,
    jar_path: Path | None = None,
    outputs_root: Path | None = None,
) -> Path:
    """Vary M for one or more N (enunciado §3: intermediate + max N).

    For each N, M runs from the provided list (typically 1..M_max). Summary rows
    keep ``n`` so plots can draw one mean+/-std series per N.
    """
    if reps < 1:
        raise ValueError("reps must be >= 1")
    if warmup < 0:
        raise ValueError("warmup must be >= 0")
    effective_seed = resolve_sweep_seed(seed)
    wraps_b = _as_bool_wraps(wraps)
    m_list = [int(v) for v in m_values]
    if not m_list:
        raise ValueError("m_values is empty")
    if any(m < 1 for m in m_list):
        raise ValueError("all m_values must be >= 1")

    if n_values is not None:
        n_list = [int(v) for v in n_values]
    elif n is not None:
        n_list = [int(n)]
    else:
        raise ValueError("provide n or n_values")
    if not n_list or any(v < 1 for v in n_list):
        raise ValueError("all n values must be >= 1")

    # Reject M above the CIM maximum up front (Java would also error).
    m_max = max_allowed_m(float(l), float(rc))
    too_large = [m for m in m_list if m > m_max]
    if too_large:
        raise ValueError(
            f"M values {too_large} exceed maximum allowed M={m_max} "
            f"for L={l}, rc={rc} (need L/M > rc+2*r_max with r_max={R_MAX_DEFAULT})"
        )

    n_tag = "-".join(_fmt_param(v) for v in n_list)
    clear = (
        f"N{n_tag}_L{_fmt_param(l)}_rc{_fmt_param(rc)}_{_bc_tag(wraps_b)}"
        f"_M{m_list[0]}-{m_list[-1]}"
    )
    sweep_dir = _new_sweep_dir("m", outputs_root, clear_name=clear)
    raw_rows: list[dict[str, Any]] = []
    use_internal = _cli_assumes_internal_reps()
    effective_wraps: bool | None = None

    for n_i in n_list:
        for m in m_list:
            run_dir = sweep_dir / "runs" / f"n_{n_i}" / f"m_{m}"
            rows, eff = _run_one_param(
                n=int(n_i),
                l=float(l),
                m=m,
                rc=float(rc),
                wraps=wraps_b,
                seed=effective_seed,
                reps=reps,
                warmup=warmup,
                jar_path=jar_path,
                run_dir=run_dir,
                density_mode="free",
                rho=None,
                use_internal_reps=use_internal,
            )
            effective_wraps = eff if effective_wraps is None else (effective_wraps and eff)
            raw_rows.extend(rows)

    return _finalize_sweep(
        sweep_dir,
        request_payload={
            "sweep_type": "m",
            "n_values": n_list,
            "n": n_list[0] if len(n_list) == 1 else n_list,
            "l": float(l),
            "rc": float(rc),
            "wraps": wraps_b if effective_wraps is None else effective_wraps,
            "requested_wraps": wraps_b,
            "m_values": m_list,
            "m_max_allowed": m_max,
            "reps": int(reps),
            "warmup": int(warmup),
            "seed": effective_seed,
            "requested_seed": seed,
            "jar_path": str(jar_path) if jar_path else None,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "prefer_internal_reps": use_internal,
        },
        raw_rows=raw_rows,
    )


def sweep_n(
    *,
    l: float,
    rc: float,
    m: int,
    wraps: bool,
    n_values: Sequence[int | float],
    reps: int,
    seed: int | None = None,
    warmup: int = DEFAULT_WARMUP,
    jar_path: Path | None = None,
    outputs_root: Path | None = None,
) -> Path:
    """Vary N at free density (fixed L). Write CSVs under ``outputs/<sweep_id>/``."""
    if reps < 1:
        raise ValueError("reps must be >= 1")
    if warmup < 0:
        raise ValueError("warmup must be >= 0")
    effective_seed = resolve_sweep_seed(seed)
    wraps_b = _as_bool_wraps(wraps)
    n_list = [int(v) for v in n_values]
    if not n_list:
        raise ValueError("n_values is empty")
    if any(n < 1 for n in n_list):
        raise ValueError("all n_values must be >= 1")
    m_max = max_allowed_m(float(l), float(rc))
    if int(m) > m_max:
        raise ValueError(
            f"M={m} exceeds maximum allowed M={m_max} for L={l}, rc={rc}"
        )

    clear = (
        f"L{_fmt_param(l)}_M{_fmt_param(m)}_rc{_fmt_param(rc)}_{_bc_tag(wraps_b)}"
        f"_N{n_list[0]}-{n_list[-1]}"
    )
    sweep_dir = _new_sweep_dir("n", outputs_root, clear_name=clear)
    raw_rows: list[dict[str, Any]] = []
    use_internal = _cli_assumes_internal_reps()
    effective_wraps: bool | None = None

    for n in n_list:
        run_dir = sweep_dir / "runs" / f"n_{n}"
        rows, eff = _run_one_param(
            n=n,
            l=float(l),
            m=int(m),
            rc=float(rc),
            wraps=wraps_b,
            seed=effective_seed,
            reps=reps,
            warmup=warmup,
            jar_path=jar_path,
            run_dir=run_dir,
            density_mode="free",
            rho=None,
            use_internal_reps=use_internal,
        )
        effective_wraps = eff if effective_wraps is None else (effective_wraps and eff)
        raw_rows.extend(rows)

    return _finalize_sweep(
        sweep_dir,
        request_payload={
            "sweep_type": "n",
            "l": float(l),
            "m": int(m),
            "rc": float(rc),
            "wraps": wraps_b if effective_wraps is None else effective_wraps,
            "requested_wraps": wraps_b,
            "n_values": n_list,
            "reps": int(reps),
            "warmup": int(warmup),
            "seed": effective_seed,
            "requested_seed": seed,
            "density_mode": "free",
            "jar_path": str(jar_path) if jar_path else None,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "prefer_internal_reps": use_internal,
        },
        raw_rows=raw_rows,
    )


def sweep_n_fixed_density(
    *,
    rho: float,
    n_values: Sequence[int | float],
    m: int,
    rc: float,
    wraps: bool,
    reps: int,
    seed: int | None = None,
    warmup: int = DEFAULT_WARMUP,
    jar_path: Path | None = None,
    outputs_root: Path | None = None,
) -> Path:
    """Vary N with ``L = sqrt(N / rho)`` per point. Write CSVs under ``outputs/<sweep_id>/``."""
    if reps < 1:
        raise ValueError("reps must be >= 1")
    if warmup < 0:
        raise ValueError("warmup must be >= 0")
    effective_seed = resolve_sweep_seed(seed)
    if rho <= 0:
        raise ValueError("rho must be positive")
    wraps_b = _as_bool_wraps(wraps)
    n_list = [int(v) for v in n_values]
    if not n_list:
        raise ValueError("n_values is empty")
    if any(n < 1 for n in n_list):
        raise ValueError("all n_values must be >= 1")

    clear = (
        f"rho{_fmt_param(rho)}_M{_fmt_param(m)}_rc{_fmt_param(rc)}_{_bc_tag(wraps_b)}"
        f"_N{n_list[0]}-{n_list[-1]}"
    )
    sweep_dir = _new_sweep_dir("n_fixed_density", outputs_root, clear_name=clear)
    raw_rows: list[dict[str, Any]] = []
    use_internal = _cli_assumes_internal_reps()
    l_by_n: dict[int, float] = {n: fixed_density_L(n, float(rho)) for n in n_list}
    invalid: list[tuple[int, float, int]] = []
    for n, l_value in l_by_n.items():
        try:
            m_max_for_n = max_allowed_m(l_value, float(rc))
        except ValueError:
            m_max_for_n = 0
        if int(m) > m_max_for_n:
            invalid.append((n, l_value, m_max_for_n))
    if invalid:
        details = ", ".join(
            f"N={n}: L={l_value:.6g}, M_max={m_max}"
            for n, l_value, m_max in invalid
        )
        raise ValueError(f"M={m} is invalid for the fixed-density sweep ({details})")
    effective_wraps: bool | None = None

    for n in n_list:
        l = l_by_n[n]
        run_dir = sweep_dir / "runs" / f"n_{n}"
        rows, eff = _run_one_param(
            n=n,
            l=l,
            m=int(m),
            rc=float(rc),
            wraps=wraps_b,
            seed=effective_seed,
            reps=reps,
            warmup=warmup,
            jar_path=jar_path,
            run_dir=run_dir,
            density_mode="fixed",
            rho=float(rho),
            use_internal_reps=use_internal,
        )
        effective_wraps = eff if effective_wraps is None else (effective_wraps and eff)
        raw_rows.extend(rows)

    return _finalize_sweep(
        sweep_dir,
        request_payload={
            "sweep_type": "n_fixed_density",
            "rho": float(rho),
            "m": int(m),
            "rc": float(rc),
            "wraps": wraps_b if effective_wraps is None else effective_wraps,
            "requested_wraps": wraps_b,
            "n_values": n_list,
            "l_by_n": {str(k): v for k, v in l_by_n.items()},
            "reps": int(reps),
            "warmup": int(warmup),
            "seed": effective_seed,
            "requested_seed": seed,
            "density_mode": "fixed",
            "jar_path": str(jar_path) if jar_path else None,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "prefer_internal_reps": use_internal,
        },
        raw_rows=raw_rows,
    )


# Back-compat stub name from scaffold (routes to vary-M if kwargs look like that).
def run_sweep(*_args: Any, **kwargs: Any) -> Path:
    """Deprecated alias -- prefer ``sweep_m`` / ``sweep_n`` / ``sweep_n_fixed_density``."""
    if "m_values" in kwargs:
        return sweep_m(**kwargs)
    if "rho" in kwargs:
        return sweep_n_fixed_density(**kwargs)
    if "n_values" in kwargs:
        return sweep_n(**kwargs)
    raise TypeError(
        "run_sweep requires m_values, n_values, or rho+n_values; "
        "use sweep_m / sweep_n / sweep_n_fixed_density"
    )
