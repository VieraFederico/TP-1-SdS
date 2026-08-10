"""Parse CIM experiment CSV outputs (combined and split layouts).

Does not recompute neighborhoods; only reads Java-exported data.
"""

from __future__ import annotations

import csv
import json
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Default particle generator radius band (soft check only).
_DEFAULT_RADIUS_MIN = 0.23
_DEFAULT_RADIUS_MAX = 0.26


@dataclass(frozen=True, slots=True)
class ParticleRecord:
    id: int
    x: float
    y: float
    radius: float


@dataclass
class RunData:
    n: int
    l: float
    particles: list[ParticleRecord]
    neighbors: dict[int, list[int]]
    wraps: bool | None = None
    metadata: dict[str, Any] | None = None
    timings: list[dict[str, Any]] | None = None


def parse_combined_csv(
    path: Path | str,
    *,
    wraps: bool | None = None,
    validate: bool = True,
) -> RunData:
    """Parse legacy combined ``output.csv`` (N, L, then particle rows)."""
    file_path = Path(path)
    if not file_path.is_file():
        raise ValueError(f"Combined CSV not found: {file_path}")

    raw_lines = file_path.read_text(encoding="utf-8").splitlines()
    lines = [ln.strip() for ln in raw_lines if ln.strip()]
    if len(lines) < 2:
        raise ValueError(
            f"Combined CSV {file_path} needs at least N and L lines; got {len(lines)}"
        )

    try:
        n = int(lines[0])
    except ValueError as exc:
        raise ValueError(f"Invalid N on line 1 of {file_path}: {lines[0]!r}") from exc
    try:
        l = float(lines[1])
    except ValueError as exc:
        raise ValueError(f"Invalid L on line 2 of {file_path}: {lines[1]!r}") from exc
    if n < 0:
        raise ValueError(f"N must be non-negative, got {n}")
    if l <= 0:
        raise ValueError(f"L must be positive, got {l}")

    particles: list[ParticleRecord] = []
    neighbors: dict[int, list[int]] = {}

    for line_no, line in enumerate(lines[2:], start=3):
        fields = [p.strip() for p in line.split(",")]
        if len(fields) < 4:
            raise ValueError(
                f"{file_path}:{line_no}: expected at least id,x,y,radius; got {line!r}"
            )
        try:
            pid = int(fields[0])
            x = float(fields[1])
            y = float(fields[2])
            radius = float(fields[3])
        except ValueError as exc:
            raise ValueError(
                f"{file_path}:{line_no}: invalid geometry fields in {line!r}"
            ) from exc

        neighbor_ids: list[int] = []
        seen_local: set[int] = set()
        for token in fields[4:]:
            if token == "":
                continue
            try:
                nid = int(token)
            except ValueError as exc:
                raise ValueError(
                    f"{file_path}:{line_no}: invalid neighbor id {token!r}"
                ) from exc
            if nid in seen_local:
                continue
            seen_local.add(nid)
            neighbor_ids.append(nid)

        particles.append(ParticleRecord(id=pid, x=x, y=y, radius=radius))
        neighbors[pid] = neighbor_ids

    if len(particles) != n:
        raise ValueError(
            f"{file_path}: header N={n} but found {len(particles)} particle rows"
        )

    run = RunData(
        n=n,
        l=l,
        particles=particles,
        neighbors=neighbors,
        wraps=wraps,
        metadata=None,
        timings=None,
    )
    if validate:
        _validate_run(run, source=str(file_path))
    return run


def parse_split_dir(output_dir: Path | str) -> RunData:
    """Parse split layout: particles.csv, neighbors.csv, optional timing/request."""
    directory = Path(output_dir)
    if not directory.is_dir():
        raise ValueError(f"Split output directory not found: {directory}")

    particles_path = directory / "particles.csv"
    neighbors_path = directory / "neighbors.csv"
    if not particles_path.is_file():
        raise ValueError(f"Missing particles.csv in {directory}")
    if not neighbors_path.is_file():
        raise ValueError(f"Missing neighbors.csv in {directory}")

    particles = _read_particles_csv(particles_path)
    known_ids = {p.id for p in particles}
    neighbors: dict[int, list[int]] = {pid: [] for pid in known_ids}
    _read_neighbors_csv(neighbors_path, neighbors, known_ids=known_ids)

    metadata: dict[str, Any] = {}
    wraps: bool | None = None
    request_path = directory / "request.json"
    if request_path.is_file():
        try:
            loaded = json.loads(request_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in {request_path}: {exc}") from exc
        if not isinstance(loaded, dict):
            raise ValueError(f"{request_path} must contain a JSON object")
        metadata = dict(loaded)
        if "wraps" in metadata:
            wraps = _coerce_bool(
                metadata["wraps"], field_name="wraps", source=str(request_path)
            )

    timings: list[dict[str, Any]] | None = None
    timing_path = directory / "timing.csv"
    if timing_path.is_file():
        timings = _read_timing_csv(timing_path)
        if wraps is None and timings and timings[0].get("wraps") is not None:
            wraps = bool(timings[0]["wraps"])

    l = _resolve_l(metadata=metadata, timings=timings, source=str(directory))
    n = len(particles)
    if "n" in metadata:
        declared_n = int(metadata["n"])
        if declared_n != n:
            raise ValueError(
                f"{directory}: request.json n={declared_n} but particles.csv has {n} rows"
            )

    run = RunData(
        n=n,
        l=l,
        particles=particles,
        neighbors=neighbors,
        wraps=wraps,
        metadata=metadata or None,
        timings=timings,
    )
    _validate_run(run, source=str(directory))
    return run


def neighbors_of(run: RunData, particle_id: int) -> set[int]:
    """Return the neighbor id set for ``particle_id`` (from file data only)."""
    known = {p.id for p in run.particles}
    if particle_id not in known:
        raise ValueError(f"Unknown particle id: {particle_id}")
    return set(run.neighbors.get(particle_id, ()))


def load_run(path: Path | str, *, wraps: bool | None = None) -> RunData:
    """Auto-detect split directory, legacy ``output.csv`` dir, or combined file."""
    target = Path(path)
    if target.is_dir():
        if (target / "particles.csv").is_file():
            run = parse_split_dir(target)
            if wraps is not None:
                run.wraps = wraps
            return run
        combined = target / "output.csv"
        if combined.is_file():
            resolved_wraps = wraps
            if resolved_wraps is None:
                request_path = target / "request.json"
                if request_path.is_file():
                    try:
                        meta = json.loads(request_path.read_text(encoding="utf-8"))
                    except json.JSONDecodeError as exc:
                        raise ValueError(f"Invalid request.json in {target}: {exc}") from exc
                    if isinstance(meta, dict) and "wraps" in meta:
                        resolved_wraps = _coerce_bool(
                            meta["wraps"], field_name="wraps", source=str(request_path)
                        )
            return parse_combined_csv(combined, wraps=resolved_wraps, validate=True)
        raise ValueError(
            f"Directory {target} is not a CIM run "
            "(missing particles.csv and output.csv)"
        )
    if target.is_file():
        return parse_combined_csv(target, wraps=wraps, validate=True)
    raise ValueError(f"Path not found: {target}")


# --- internals ----------------------------------------------------------------


def _resolve_l(
    *,
    metadata: dict[str, Any],
    timings: list[dict[str, Any]] | None,
    source: str,
) -> float:
    if "l" in metadata:
        return float(metadata["l"])
    if "L" in metadata:
        return float(metadata["L"])
    if timings:
        return float(timings[0]["l"])
    raise ValueError(
        f"{source}: cannot determine L; set request.json 'l' or provide timing.csv"
    )


def _coerce_bool(value: Any, *, field_name: str, source: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes"}:
            return True
        if lowered in {"false", "0", "no"}:
            return False
    raise ValueError(f"{source}: cannot interpret {field_name}={value!r} as bool")


def _read_particles_csv(path: Path) -> list[ParticleRecord]:
    particles: list[ParticleRecord] = []
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            raise ValueError(f"{path}: empty or missing header")
        required = {"particle_id", "x", "y", "radius"}
        header = {name.strip() for name in reader.fieldnames if name}
        missing = required - header
        if missing:
            raise ValueError(f"{path}: missing columns {sorted(missing)}")
        for row_no, row in enumerate(reader, start=2):
            try:
                pid = int(row["particle_id"])
                x = float(row["x"])
                y = float(row["y"])
                radius = float(row["radius"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{row_no}: invalid particle row {row}") from exc
            particles.append(ParticleRecord(id=pid, x=x, y=y, radius=radius))
    return particles


def _read_neighbors_csv(
    path: Path,
    neighbors: dict[int, list[int]],
    *,
    known_ids: set[int],
) -> None:
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            raise ValueError(f"{path}: empty or missing header")
        required = {"particle_id", "neighbor_id"}
        header = {name.strip() for name in reader.fieldnames if name}
        missing = required - header
        if missing:
            raise ValueError(f"{path}: missing columns {sorted(missing)}")
        for row_no, row in enumerate(reader, start=2):
            try:
                pid = int(row["particle_id"])
                nid = int(row["neighbor_id"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{row_no}: invalid neighbor row {row}") from exc
            if pid not in known_ids:
                raise ValueError(f"{path}:{row_no}: unknown particle_id {pid}")
            if nid not in known_ids:
                raise ValueError(f"{path}:{row_no}: unknown neighbor_id {nid}")
            bucket = neighbors.setdefault(pid, [])
            if nid not in bucket:
                bucket.append(nid)


def _read_timing_csv(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            raise ValueError(f"{path}: empty or missing header")
        required = {
            "n",
            "m",
            "l",
            "rc",
            "wraps",
            "seed",
            "rep",
            "algorithm_elapsed_ns",
        }
        header = {name.strip() for name in reader.fieldnames if name}
        missing = required - header
        if missing:
            raise ValueError(f"{path}: missing columns {sorted(missing)}")
        for row_no, row in enumerate(reader, start=2):
            try:
                parsed: dict[str, Any] = {
                    "n": int(row["n"]),
                    "m": int(row["m"]),
                    "l": float(row["l"]),
                    "rc": float(row["rc"]),
                    "wraps": _coerce_bool(
                        row["wraps"], field_name="wraps", source=f"{path}:{row_no}"
                    ),
                    "seed": int(row["seed"]),
                    "rep": int(row["rep"]),
                    "algorithm_elapsed_ns": int(row["algorithm_elapsed_ns"]),
                }
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{row_no}: invalid timing row {row}") from exc
            rows.append(parsed)
    return rows


def _validate_run(run: RunData, *, source: str) -> None:
    ids = [p.id for p in run.particles]
    if len(ids) != len(set(ids)):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        raise ValueError(f"{source}: duplicate particle ids: {dupes}")

    id_set = set(ids)
    if run.n != len(run.particles):
        raise ValueError(
            f"{source}: n={run.n} does not match particle count {len(run.particles)}"
        )

    for p in run.particles:
        if not (0.0 <= p.x < run.l):
            raise ValueError(
                f"{source}: particle {p.id} x={p.x} outside [0, L) with L={run.l}"
            )
        if not (0.0 <= p.y < run.l):
            raise ValueError(
                f"{source}: particle {p.id} y={p.y} outside [0, L) with L={run.l}"
            )
        if not (_DEFAULT_RADIUS_MIN <= p.radius <= _DEFAULT_RADIUS_MAX):
            warnings.warn(
                f"{source}: particle {p.id} radius={p.radius} outside default "
                f"generator band [{_DEFAULT_RADIUS_MIN}, {_DEFAULT_RADIUS_MAX}]",
                UserWarning,
                stacklevel=2,
            )

    for pid, nids in run.neighbors.items():
        if pid not in id_set:
            raise ValueError(f"{source}: neighbors map has unknown particle id {pid}")
        for nid in nids:
            if nid not in id_set:
                raise ValueError(
                    f"{source}: particle {pid} lists unknown neighbor id {nid}"
                )
            if nid == pid:
                raise ValueError(f"{source}: particle {pid} lists itself as neighbor")

    for pid, nids in run.neighbors.items():
        for nid in nids:
            back = run.neighbors.get(nid, [])
            if pid not in back:
                warnings.warn(
                    f"{source}: asymmetric neighbor pair {pid}->{nid} "
                    f"(missing {nid}->{pid})",
                    UserWarning,
                    stacklevel=2,
                )
