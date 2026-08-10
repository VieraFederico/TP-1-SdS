"""Timing plots (mean +/- std) from sweep summary CSVs. Plotly HTML in the browser."""

from __future__ import annotations

import math
import warnings
from pathlib import Path
from typing import Sequence

import pandas as pd
import plotly.graph_objects as go

from viz.browser import open_html


def wraps_mode_label(wraps_value: object) -> str:
    """Human label for boundary-condition mode."""
    if isinstance(wraps_value, str):
        s = wraps_value.strip().lower()
        if s in ("1", "true", "yes", "periodic", "wrap"):
            return "Periodic boundaries"
        if s in ("0", "false", "no", "walls", "nowrap", "no-wrap"):
            return "Walls (no periodic boundaries)"
    if wraps_value is True or wraps_value == 1:
        return "Periodic boundaries"
    if wraps_value is False or wraps_value == 0:
        return "Walls (no periodic boundaries)"
    return f"boundaries={wraps_value}"


def _coerce_wraps_series(series: pd.Series) -> pd.Series:
    def _one(v: object) -> bool | object:
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if math.isnan(float(v)):
                return v
            return bool(int(v))
        if isinstance(v, str):
            s = v.strip().lower()
            if s in ("true", "1", "yes"):
                return True
            if s in ("false", "0", "no", ""):
                return False
        return v

    return series.map(_one)


def _load_summary(summary_csv: Path) -> pd.DataFrame:
    path = Path(summary_csv)
    if not path.is_file():
        raise FileNotFoundError(f"summary CSV not found: {path}")
    df = pd.read_csv(path)
    if df.empty:
        raise ValueError(f"summary CSV is empty: {path}")
    if "wraps" in df.columns:
        df["wraps"] = _coerce_wraps_series(df["wraps"])
    for col in ("mean_elapsed_ns", "std_elapsed_ns", "n", "m", "l", "rc", "count"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def _unique_wraps_label(df: pd.DataFrame) -> str:
    if "wraps" not in df.columns or df["wraps"].isna().all():
        return "boundaries unknown"
    uniq = list(pd.unique(df["wraps"].dropna()))
    if len(uniq) == 1:
        return wraps_mode_label(uniq[0])
    return "mixed boundaries (" + ", ".join(wraps_mode_label(u) for u in uniq) + ")"


def should_use_log_scale(values: Sequence[float], *, ratio_threshold: float = 10.0) -> bool:
    """Heuristic: log axes when positive finite values span >= one order of magnitude."""
    finite = [float(v) for v in values if v is not None and math.isfinite(float(v)) and float(v) > 0]
    if len(finite) < 2:
        return False
    return (max(finite) / min(finite)) >= ratio_threshold


def _warn_if_no_java_timing(df: pd.DataFrame, *, context: str) -> bool:
    means = pd.to_numeric(df.get("mean_elapsed_ns"), errors="coerce")
    if means.notna().sum() == 0:
        warnings.warn(
            f"{context}: no finite mean_elapsed_ns (legacy Java timing missing). "
            "Skipping plot series that would pretend Python wall-clock is the metric.",
            UserWarning,
            stacklevel=3,
        )
        return True
    return False


def optimum_m_from_summary(summary_csv: Path | str) -> int | None:
    """Return M with the lowest finite mean CIM time, or None if timing is unavailable."""
    df = _load_summary(Path(summary_csv))
    if "m" not in df.columns or "mean_elapsed_ns" not in df.columns:
        return None
    plot_df = df.dropna(subset=["mean_elapsed_ns", "m"])
    if plot_df.empty:
        return None
    idx = plot_df["mean_elapsed_ns"].idxmin()
    return int(plot_df.loc[idx, "m"])


def _empty_figure(title: str, message: str) -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(
        text=message,
        xref="paper",
        yref="paper",
        x=0.5,
        y=0.5,
        showarrow=False,
        font={"size": 14},
        align="center",
    )
    fig.update_layout(
        title=title,
        xaxis={"visible": False},
        yaxis={"visible": False},
        template="plotly_white",
        height=480,
    )
    return fig


def _write_and_open(fig: go.Figure, out: Path, *, show: bool) -> Path:
    out = Path(out)
    if out.suffix.lower() != ".html":
        out = out.with_suffix(".html")
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.write_html(str(out), include_plotlyjs=True, full_html=True)
    if show:
        open_html(out, block=True)
    return out


def _apply_axis_scales(fig: go.Figure, xs: Sequence[float], ys: Sequence[float]) -> None:
    if should_use_log_scale(ys):
        fig.update_yaxes(type="log")
    if should_use_log_scale(xs):
        fig.update_xaxes(type="log")


def plot_time_vs_m(
    summary_csv: Path,
    *,
    out_path: Path | None = None,
    show: bool = True,
) -> Path:
    """Plot mean +/- std CIM time vs M from a vary-M ``timing_summary.csv``."""
    df = _load_summary(Path(summary_csv))
    if "m" not in df.columns:
        raise ValueError("summary CSV missing m column")

    df = df.sort_values("m")
    wraps_lbl = _unique_wraps_label(df)
    out = Path(out_path) if out_path is not None else Path(summary_csv).with_name("time_vs_m.html")
    title = f"CIM time vs M -- {wraps_lbl}"

    if _warn_if_no_java_timing(df, context="plot_time_vs_m"):
        fig = _empty_figure(
            title,
            "No Java algorithm_elapsed_ns available<br>(legacy Main -- cannot plot CIM timing)",
        )
        return _write_and_open(fig, out, show=show)

    plot_df = df.dropna(subset=["mean_elapsed_ns"])
    x = plot_df["m"].to_numpy(dtype=float)
    y = plot_df["mean_elapsed_ns"].to_numpy(dtype=float)
    yerr = plot_df["std_elapsed_ns"].fillna(0).to_numpy(dtype=float)

    fig = go.Figure(
        data=[
            go.Scatter(
                x=x,
                y=y,
                error_y={"type": "data", "array": yerr, "visible": True},
                mode="lines+markers",
                name=wraps_lbl,
            )
        ]
    )
    fig.update_layout(
        title=title,
        xaxis_title="M (cells per side)",
        yaxis_title="algorithm_elapsed_ns (mean +/- std)",
        template="plotly_white",
        hovermode="x unified",
        height=520,
    )
    _apply_axis_scales(fig, x.astype(float), y.astype(float))
    return _write_and_open(fig, out, show=show)


def plot_time_vs_n(
    summary_csv: Path,
    *,
    out_path: Path | None = None,
    show: bool = True,
    overlay_csv: Path | None = None,
) -> Path:
    """Plot mean +/- std CIM time vs N; optional fixed-density overlay CSV."""
    df = _load_summary(Path(summary_csv))
    if "n" not in df.columns:
        raise ValueError("summary CSV missing n column")

    df = df.sort_values("n")
    wraps_lbl = _unique_wraps_label(df)
    out = Path(out_path) if out_path is not None else Path(summary_csv).with_name("time_vs_n.html")
    title = f"CIM time vs N -- {wraps_lbl}"

    overlay: pd.DataFrame | None = None
    if overlay_csv is not None:
        overlay = _load_summary(Path(overlay_csv)).sort_values("n")
        main_wraps = set(pd.unique(df["wraps"].dropna())) if "wraps" in df.columns else set()
        ov_wraps = set(pd.unique(overlay["wraps"].dropna())) if "wraps" in overlay.columns else set()
        if main_wraps and ov_wraps and main_wraps != ov_wraps:
            warnings.warn(
                f"plot_time_vs_n: wraps mismatch between series {main_wraps} vs overlay {ov_wraps}; "
                "prefer same wraps for free vs fixed-density comparison.",
                UserWarning,
                stacklevel=2,
            )

    main_empty = _warn_if_no_java_timing(df, context="plot_time_vs_n(main)")
    overlay_empty = (
        _warn_if_no_java_timing(overlay, context="plot_time_vs_n(overlay)")
        if overlay is not None
        else True
    )
    if main_empty and overlay_empty:
        fig = _empty_figure(
            title,
            "No Java algorithm_elapsed_ns available<br>(legacy Main -- cannot plot CIM timing)",
        )
        return _write_and_open(fig, out, show=show)

    fig = go.Figure()
    all_y: list[float] = []
    all_x: list[float] = []

    def _series_label(frame: pd.DataFrame, default: str) -> str:
        mode = None
        if "density_mode" in frame.columns and frame["density_mode"].notna().any():
            mode = str(frame["density_mode"].dropna().iloc[0])
        w = _unique_wraps_label(frame)
        if mode == "fixed":
            return f"Fixed density -- {w}"
        if mode == "free":
            return f"Free density -- {w}"
        return f"{default} -- {w}"

    if not main_empty:
        plot_df = df.dropna(subset=["mean_elapsed_ns"])
        x = plot_df["n"].to_numpy(dtype=float)
        y = plot_df["mean_elapsed_ns"].to_numpy(dtype=float)
        yerr = plot_df["std_elapsed_ns"].fillna(0).to_numpy(dtype=float)
        fig.add_trace(
            go.Scatter(
                x=x,
                y=y,
                error_y={"type": "data", "array": yerr, "visible": True},
                mode="lines+markers",
                name=_series_label(plot_df, "main"),
            )
        )
        all_y.extend(float(v) for v in y)
        all_x.extend(float(v) for v in x)

    if overlay is not None and not overlay_empty:
        ov = overlay.dropna(subset=["mean_elapsed_ns"])
        x2 = ov["n"].to_numpy(dtype=float)
        y2 = ov["mean_elapsed_ns"].to_numpy(dtype=float)
        yerr2 = ov["std_elapsed_ns"].fillna(0).to_numpy(dtype=float)
        fig.add_trace(
            go.Scatter(
                x=x2,
                y=y2,
                error_y={"type": "data", "array": yerr2, "visible": True},
                mode="lines+markers",
                name=_series_label(ov, "overlay"),
                line={"dash": "dash"},
            )
        )
        all_y.extend(float(v) for v in y2)
        all_x.extend(float(v) for v in x2)

    fig.update_layout(
        title=title,
        xaxis_title="N (particle count)",
        yaxis_title="algorithm_elapsed_ns (mean +/- std)",
        template="plotly_white",
        hovermode="x unified",
        height=520,
    )
    _apply_axis_scales(fig, all_x, all_y)
    return _write_and_open(fig, out, show=show)


def plot_timings(summary_csv: Path, *args, **kwargs):
    """Deprecated alias -- dispatches to ``plot_time_vs_m`` or ``plot_time_vs_n`` via ``kind``."""
    kind = kwargs.pop("kind", None)
    if kind == "n" or "overlay_csv" in kwargs:
        return plot_time_vs_n(summary_csv, *args, **kwargs)
    return plot_time_vs_m(summary_csv, *args, **kwargs)
