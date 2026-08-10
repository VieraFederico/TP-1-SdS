"""Gráficos científicos para los barridos temporales del CIM.

Los puntos representan la media de las mediciones Java y las barras verticales
representan un desvío estándar muestral. La leyenda se coloca debajo del área
de datos para no ocultar ninguna observación.
"""

from __future__ import annotations

import json
import math
import warnings
from pathlib import Path
from typing import Any, Sequence

import matplotlib

# Exportación PNG reproducible incluso en Windows/WSL sin interfaz gráfica.
matplotlib.use("Agg", force=True)

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.ticker import MaxNLocator

_NS_TO_MS = 1e-6
_COLORS = ("#0072B2", "#D55E00", "#009E73", "#CC79A7")


def wraps_mode_label(wraps_value: object) -> str:
    """Etiqueta en español para las condiciones de contorno."""
    if isinstance(wraps_value, str):
        value = wraps_value.strip().lower()
        if value in ("1", "true", "yes", "periodic", "wrap"):
            return "periódicas"
        if value in ("0", "false", "no", "walls", "nowrap", "no-wrap"):
            return "paredes"
    if wraps_value is True or wraps_value == 1:
        return "periódicas"
    if wraps_value is False or wraps_value == 0:
        return "paredes"
    return f"desconocidas ({wraps_value})"


def _coerce_wraps_series(series: pd.Series) -> pd.Series:
    def _one(value: object) -> bool | object:
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if math.isnan(float(value)):
                return value
            return bool(int(value))
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in ("true", "1", "yes"):
                return True
            if normalized in ("false", "0", "no", ""):
                return False
        return value

    return series.map(_one)


def _load_summary(summary_csv: Path) -> pd.DataFrame:
    path = Path(summary_csv)
    if not path.is_file():
        raise FileNotFoundError(f"No se encontró el resumen temporal: {path}")
    frame = pd.read_csv(path)
    if frame.empty:
        raise ValueError(f"El resumen temporal está vacío: {path}")
    if "wraps" in frame.columns:
        frame["wraps"] = _coerce_wraps_series(frame["wraps"])
    for column in (
        "mean_elapsed_ns",
        "std_elapsed_ns",
        "n",
        "m",
        "l",
        "rc",
        "count",
        "rho",
    ):
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return frame


def _load_request_meta(summary_csv: Path) -> dict[str, Any]:
    path = Path(summary_csv).parent / "request.json"
    if not path.is_file():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def should_use_log_scale(
    values: Sequence[float],
    *,
    ratio_threshold: float = 100.0,
) -> bool:
    """Usar log sólo cuando los datos abarcan al menos dos órdenes de magnitud."""
    finite = [
        float(value)
        for value in values
        if value is not None and math.isfinite(float(value)) and float(value) > 0
    ]
    return len(finite) >= 2 and max(finite) / min(finite) >= ratio_threshold


def _warn_if_no_java_timing(frame: pd.DataFrame, *, context: str) -> bool:
    if "mean_elapsed_ns" not in frame.columns:
        warnings.warn(
            f"{context}: falta la columna mean_elapsed_ns.",
            UserWarning,
            stacklevel=3,
        )
        return True
    means = pd.to_numeric(frame["mean_elapsed_ns"], errors="coerce")
    if means.notna().sum() != 0:
        return False
    warnings.warn(
        f"{context}: no hay mediciones Java válidas para graficar.",
        UserWarning,
        stacklevel=3,
    )
    return True


def optimum_m_by_n(summary_csv: Path | str) -> dict[int, int]:
    """M óptimo por N, definido como el de menor tiempo medio medido."""
    frame = _load_summary(Path(summary_csv))
    if "m" not in frame.columns or "mean_elapsed_ns" not in frame.columns:
        return {}
    valid = frame.dropna(subset=["mean_elapsed_ns", "m"])
    if valid.empty:
        return {}
    if "n" not in valid.columns or valid["n"].isna().all():
        index = valid["mean_elapsed_ns"].idxmin()
        return {-1: int(valid.loc[index, "m"])}
    result: dict[int, int] = {}
    for n_value, group in valid.groupby("n", sort=True):
        index = group["mean_elapsed_ns"].idxmin()
        result[int(n_value)] = int(group.loc[index, "m"])
    return result


def optimum_m_from_summary(
    summary_csv: Path | str,
    *,
    n: int | None = None,
) -> int | None:
    """Devuelve M óptimo; exige N cuando el archivo contiene varias curvas."""
    by_n = optimum_m_by_n(summary_csv)
    if not by_n:
        return None
    if n is not None:
        return by_n.get(int(n))
    if len(by_n) == 1:
        return next(iter(by_n.values()))
    return None


def _fmt(value: object) -> str:
    if value is None:
        return "?"
    if isinstance(value, bool):
        return "sí" if value else "no"
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    try:
        number = float(value)
        if math.isnan(number):
            return "?"
        if number.is_integer():
            return str(int(number))
        return f"{number:g}"
    except (TypeError, ValueError):
        return str(value)


def _unique_value(frame: pd.DataFrame, column: str, meta: dict[str, Any]) -> object | None:
    if column in frame.columns and not frame[column].dropna().empty:
        values = list(pd.unique(frame[column].dropna()))
        if len(values) == 1:
            return values[0]
    return meta.get(column)


def _subtitle(frame: pd.DataFrame, meta: dict[str, Any], *, include_l: bool) -> str:
    parts: list[str] = []
    if include_l:
        l_value = _unique_value(frame, "l", meta)
        if l_value is not None:
            parts.append(f"L = {_fmt(l_value)}")
    rc_value = _unique_value(frame, "rc", meta)
    if rc_value is not None:
        parts.append(rf"$r_c$ = {_fmt(rc_value)}")
    parts.append(r"$r_i \sim U[0.23,\,0.26]$")
    wraps_value = _unique_value(frame, "wraps", meta)
    if wraps_value is not None:
        parts.append(f"contorno: {wraps_mode_label(wraps_value)}")
    repetitions = meta.get("reps")
    if repetitions is None and "count" in frame.columns and frame["count"].notna().any():
        repetitions = int(frame["count"].max())
    if repetitions is not None:
        parts.append(f"repeticiones = {_fmt(repetitions)}")
    warmup = meta.get("warmup")
    if warmup is not None:
        parts.append(f"calentamiento = {_fmt(warmup)}")
    return "   |   ".join(parts)


def _new_figure(title: str, subtitle: str) -> tuple[plt.Figure, plt.Axes]:
    plt.rcParams.update(
        {
            "font.size": 11,
            "axes.titlesize": 15,
            "axes.labelsize": 13,
            "xtick.labelsize": 10,
            "ytick.labelsize": 10,
            "legend.fontsize": 10,
        }
    )
    figure, axes = plt.subplots(figsize=(10.5, 7.2))
    figure.suptitle(title, fontsize=16, fontweight="normal", y=0.975)
    if subtitle:
        figure.text(0.5, 0.925, subtitle, ha="center", va="center", fontsize=10)
    axes.grid(True, which="major", linestyle="--", linewidth=0.8, alpha=0.35)
    axes.grid(True, which="minor", linestyle=":", linewidth=0.6, alpha=0.20)
    axes.spines["top"].set_visible(False)
    axes.spines["right"].set_visible(False)
    axes.tick_params(direction="out")
    return figure, axes


def _error_values(y: np.ndarray, std: np.ndarray) -> tuple[np.ndarray, bool]:
    """Keep the physical lower whisker at zero and report whether it was clipped."""
    std = np.nan_to_num(std, nan=0.0, posinf=0.0, neginf=0.0)
    clipped = bool(np.any(std > y))
    return np.vstack((np.minimum(std, y), std)), clipped


def _finish_layout(
    figure: plt.Figure,
    axes: plt.Axes,
    *,
    legend_columns: int,
    clipped: bool,
) -> None:
    handles, labels = axes.get_legend_handles_labels()
    if handles:
        figure.legend(
            handles,
            labels,
            title="Series",
            loc="lower center",
            bbox_to_anchor=(0.5, 0.075),
            ncol=max(1, legend_columns),
            frameon=True,
            fancybox=False,
            edgecolor="#666666",
        )
    note = "Puntos: media muestral. Barras: ±1 desvío estándar muestral."
    if clipped:
        note += " Los límites inferiores negativos se truncaron en cero."
    figure.text(0.5, 0.022, note, ha="center", va="center", fontsize=9, color="#444444")
    figure.subplots_adjust(left=0.11, right=0.97, top=0.86, bottom=0.25)


def _open_png(path: Path) -> None:
    """Abrir el PNG con el visor del sistema, sin convertirlo en una medición."""
    import os
    import shutil
    import subprocess
    import sys

    resolved = path.resolve()
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(resolved))  # type: ignore[attr-defined]
            return
        if os.environ.get("WSL_DISTRO_NAME") or Path("/proc/version").is_file():
            converted = subprocess.run(
                ["wslpath", "-w", str(resolved)],
                check=False,
                capture_output=True,
                text=True,
            ).stdout.strip()
            if converted:
                subprocess.Popen(
                    ["cmd.exe", "/c", "start", "", converted],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return
        if shutil.which("xdg-open"):
            subprocess.Popen(
                ["xdg-open", str(resolved)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    except OSError:
        pass


def _save_and_maybe_show(figure: plt.Figure, out: Path, *, show: bool) -> Path:
    output = Path(out)
    if output.suffix.lower() != ".png":
        output = output.with_suffix(".png")
    output.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(figure)
    print(f"Figura guardada: {output}")
    if show:
        _open_png(output)
        try:
            input("Presione Enter cuando termine de revisar la figura…")
        except EOFError:
            pass
    return output


def _empty_png(out: Path, title: str, message: str, *, show: bool) -> Path:
    figure, axes = plt.subplots(figsize=(9, 5))
    axes.axis("off")
    axes.set_title(title)
    axes.text(0.5, 0.5, message, ha="center", va="center", fontsize=12, wrap=True)
    return _save_and_maybe_show(figure, out, show=show)


def plot_time_vs_m(
    summary_csv: Path,
    *,
    out_path: Path | None = None,
    show: bool = True,
) -> Path:
    """Punto 3: tiempo medio en función de M para los dos valores de N."""
    summary_csv = Path(summary_csv)
    frame = _load_summary(summary_csv)
    if "m" not in frame.columns:
        raise ValueError("El resumen no contiene la columna m")
    output = Path(out_path) if out_path is not None else summary_csv.with_name("time_vs_m.png")
    title = "Tiempo de ejecución del CIM en función de M"
    if _warn_if_no_java_timing(frame, context="plot_time_vs_m"):
        return _empty_png(output, title, "No hay mediciones Java válidas.", show=show)

    meta = _load_request_meta(summary_csv)
    valid = frame.dropna(subset=["mean_elapsed_ns", "m"]).copy()
    if valid.empty:
        return _empty_png(output, title, "No hay pares (M, tiempo) válidos.", show=show)
    if "std_elapsed_ns" not in valid.columns:
        valid["std_elapsed_ns"] = 0.0
    valid["std_elapsed_ns"] = valid["std_elapsed_ns"].fillna(0.0)

    figure, axes = _new_figure(title, _subtitle(valid, meta, include_l=True))
    groups = list(valid.groupby("n", sort=True)) if "n" in valid.columns else [(-1, valid)]
    all_m: set[int] = set()
    all_y: list[float] = []
    any_clipped = False

    for index, (n_value, group) in enumerate(groups):
        group = group.sort_values("m")
        x = group["m"].to_numpy(dtype=float)
        y = group["mean_elapsed_ns"].to_numpy(dtype=float) * _NS_TO_MS
        std = group["std_elapsed_ns"].to_numpy(dtype=float) * _NS_TO_MS
        yerr, clipped = _error_values(y, std)
        any_clipped = any_clipped or clipped
        color = _COLORS[index % len(_COLORS)]
        optimum_index = int(np.argmin(y))
        optimum_m = int(x[optimum_index])
        label = f"N = {int(n_value)}   (M óptimo = {optimum_m})" if n_value >= 0 else "CIM"
        axes.errorbar(
            x,
            y,
            yerr=yerr,
            fmt="o-",
            color=color,
            ecolor=color,
            linewidth=1.8,
            elinewidth=1.1,
            capsize=3.5,
            capthick=1.0,
            markersize=6,
            label=label,
            zorder=3,
        )
        axes.scatter(
            [optimum_m],
            [y[optimum_index]],
            marker="*",
            s=150,
            color=color,
            edgecolor="white",
            linewidth=0.8,
            zorder=5,
        )
        all_m.update(int(value) for value in x)
        all_y.extend(float(value) for value in y)

    axes.set_xlabel("M (cantidad de celdas por lado)")
    axes.set_ylabel("Tiempo medio de ejecución del CIM (ms)")
    axes.set_xticks(sorted(all_m))
    axes.set_xlim(min(all_m) - 0.4, max(all_m) + 0.4)
    axes.axvline(1, color="#777777", linestyle=":", linewidth=1.1, zorder=1)
    axes.annotate(
        "fuerza bruta",
        xy=(1, 1),
        xycoords=("data", "axes fraction"),
        xytext=(6, -8),
        textcoords="offset points",
        ha="left",
        va="top",
        fontsize=9,
        color="#555555",
    )
    if should_use_log_scale(all_y):
        axes.set_yscale("log")
    else:
        axes.set_ylim(bottom=0)
    _finish_layout(figure, axes, legend_columns=min(2, len(groups)), clipped=any_clipped)
    return _save_and_maybe_show(figure, output, show=show)


def _density_mode(frame: pd.DataFrame) -> str:
    if "density_mode" not in frame.columns or frame["density_mode"].dropna().empty:
        return "free"
    return str(frame["density_mode"].dropna().iloc[0]).strip().lower()


def _n_series_label(frame: pd.DataFrame, meta: dict[str, Any]) -> str:
    mode = _density_mode(frame)
    m_value = _unique_value(frame, "m", meta)
    if mode == "fixed":
        rho_value = _unique_value(frame, "rho", meta)
        return f"Densidad fija (ρ = {_fmt(rho_value)}, M = {_fmt(m_value)})"
    l_value = _unique_value(frame, "l", meta)
    return f"Densidad libre (L = {_fmt(l_value)}, M = {_fmt(m_value)})"


def plot_time_vs_n(
    summary_csv: Path,
    *,
    out_path: Path | None = None,
    show: bool = True,
    overlay_csv: Path | None = None,
) -> Path:
    """Puntos 4.1/4.2: tiempo medio en función de N, con superposición opcional."""
    summary_csv = Path(summary_csv)
    main = _load_summary(summary_csv)
    if "n" not in main.columns:
        raise ValueError("El resumen no contiene la columna n")
    main_meta = _load_request_meta(summary_csv)
    datasets: list[tuple[pd.DataFrame, dict[str, Any]]] = [(main, main_meta)]

    if overlay_csv is not None:
        overlay_path = Path(overlay_csv)
        overlay = _load_summary(overlay_path)
        overlay_meta = _load_request_meta(overlay_path)
        main_wraps = set(pd.unique(main["wraps"].dropna())) if "wraps" in main.columns else set()
        overlay_wraps = (
            set(pd.unique(overlay["wraps"].dropna())) if "wraps" in overlay.columns else set()
        )
        if main_wraps and overlay_wraps and main_wraps != overlay_wraps:
            raise ValueError("Las curvas a superponer usan condiciones de contorno diferentes")
        datasets.append((overlay, overlay_meta))

    # Convención del enunciado: densidad libre primero, densidad fija después.
    datasets.sort(key=lambda item: 1 if _density_mode(item[0]) == "fixed" else 0)
    output = Path(out_path) if out_path is not None else summary_csv.with_name("time_vs_n.png")
    title = "Tiempo de ejecución del CIM en función de N"
    if all(_warn_if_no_java_timing(data, context="plot_time_vs_n") for data, _ in datasets):
        return _empty_png(output, title, "No hay mediciones Java válidas.", show=show)

    subtitle_frame, subtitle_meta = datasets[0]
    figure, axes = _new_figure(
        title,
        _subtitle(subtitle_frame, subtitle_meta, include_l=False),
    )
    all_x: list[float] = []
    all_y: list[float] = []
    any_clipped = False

    for index, (data, meta) in enumerate(datasets):
        valid = data.dropna(subset=["mean_elapsed_ns", "n"]).sort_values("n").copy()
        if valid.empty:
            continue
        if "std_elapsed_ns" not in valid.columns:
            valid["std_elapsed_ns"] = 0.0
        x = valid["n"].to_numpy(dtype=float)
        y = valid["mean_elapsed_ns"].to_numpy(dtype=float) * _NS_TO_MS
        std = valid["std_elapsed_ns"].fillna(0.0).to_numpy(dtype=float) * _NS_TO_MS
        yerr, clipped = _error_values(y, std)
        any_clipped = any_clipped or clipped
        fixed = _density_mode(valid) == "fixed"
        axes.errorbar(
            x,
            y,
            yerr=yerr,
            fmt="s--" if fixed else "o-",
            color=_COLORS[index % len(_COLORS)],
            ecolor=_COLORS[index % len(_COLORS)],
            linewidth=1.8,
            elinewidth=1.1,
            capsize=3.5,
            capthick=1.0,
            markersize=6,
            label=_n_series_label(valid, meta),
            zorder=3,
        )
        all_x.extend(float(value) for value in x)
        all_y.extend(float(value) for value in y)

    axes.set_xlabel("N (cantidad de partículas)")
    axes.set_ylabel("Tiempo medio de ejecución del CIM (ms)")
    if should_use_log_scale(all_x):
        axes.set_xscale("log")
    else:
        axes.xaxis.set_major_locator(MaxNLocator(integer=True, nbins=10))
        axes.set_xlim(left=0)
    if should_use_log_scale(all_y):
        axes.set_yscale("log")
    else:
        axes.set_ylim(bottom=0)
    _finish_layout(
        figure,
        axes,
        legend_columns=min(2, len(datasets)),
        clipped=any_clipped,
    )
    return _save_and_maybe_show(figure, output, show=show)


def plot_timings(summary_csv: Path, *args: Any, **kwargs: Any) -> Path:
    """Alias compatible: despacha al gráfico de M o de N."""
    kind = kwargs.pop("kind", None)
    if kind == "n" or "overlay_csv" in kwargs:
        return plot_time_vs_n(summary_csv, *args, **kwargs)
    return plot_time_vs_m(summary_csv, *args, **kwargs)
