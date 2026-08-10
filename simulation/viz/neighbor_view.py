"""Interactive click-to-highlight neighbor viewer (Plotly -> browser).

Color scheme (display only -- neighbor sets come from Java/parser adjacency):
  selected  -> strong red   (#d62728)
  neighbors -> blue         (#1f77b4)
  others    -> muted gray   (#b0b0b0)
  edges     -> neighbor blue (straight chords; OK when wraps=true)

Boundary labels in title/legend:
  True  -> "Periodic boundaries"
  False -> "Walls (no periodic boundaries)"
  None  -> "Boundaries unknown"
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

from viz.browser import open_html

if TYPE_CHECKING:
    from parsing.parse_output import RunData
else:
    RunData = Any  # noqa: N816 -- runtime structural; real type from parse_output

COLOR_SELECTED = "#d62728"
COLOR_NEIGHBOR = "#1f77b4"
COLOR_OTHER = "#b0b0b0"
COLOR_EDGE = "#1f77b4"
COLOR_DOMAIN = "#444444"


def wraps_label(wraps: bool | None) -> str:
    """Human-readable boundary-condition label for titles/legends."""
    if wraps is True:
        return "Periodic boundaries"
    if wraps is False:
        return "Walls (no periodic boundaries)"
    return "Boundaries unknown"


def neighbor_ids_for(run: RunData, particle_id: int) -> set[int]:
    """Thin helper -- call parse_output.neighbors_of, do not recompute distances."""
    from parsing.parse_output import neighbors_of

    return set(neighbors_of(run, particle_id))


def selection_highlight_sets(
    run: RunData, selected_id: int
) -> tuple[set[int], set[int], set[int]]:
    """Returns (selected, neighbors, others) id sets from parser adjacency."""
    all_ids = {_particle_id(p) for p in run.particles}
    selected = {selected_id}
    neighbors = neighbor_ids_for(run, selected_id) - selected
    others = all_ids - selected - neighbors
    return selected, neighbors, others


def show_neighbor_view(
    run: RunData,
    *,
    title: str | None = None,
    block: bool = True,
    out_html: Path | str | None = None,
) -> Path:
    """Open an interactive browser figure: click a particle to highlight neighbors."""
    particles = list(run.particles)
    if not particles:
        raise ValueError("RunData has no particles to display")

    L = float(run.l)
    wraps = getattr(run, "wraps", None)
    bc = wraps_label(wraps)
    base_title = title if title is not None else "CIM neighbor view"

    ids = [_particle_id(p) for p in particles]
    xs = [float(p.x) for p in particles]
    ys = [float(p.y) for p in particles]
    radii = [float(p.radius) for p in particles]
    id_to_index = {int(pid): i for i, pid in enumerate(ids)}

    adjacency: dict[str, list[int]] = {}
    for pid in ids:
        adjacency[str(int(pid))] = sorted(int(n) for n in neighbor_ids_for(run, int(pid)))

    # Marker size ~ radius (screen pixels); floor so tiny r stays clickable.
    sizes = [max(10.0, (r / max(L, 1e-12)) * 220.0) for r in radii]
    colors = [COLOR_OTHER] * len(ids)
    hover = [
        f"id={pid}<br>x={x:.4f}<br>y={y:.4f}<br>r={r:.4f}"
        for pid, x, y, r in zip(ids, xs, ys, radii, strict=True)
    ]

    fig = go.Figure()
    fig.add_shape(
        type="rect",
        x0=0,
        y0=0,
        x1=L,
        y1=L,
        line={"color": COLOR_DOMAIN, "width": 2},
        fillcolor="rgba(0,0,0,0)",
    )
    fig.add_trace(
        go.Scatter(
            x=xs,
            y=ys,
            mode="markers",
            name="particles",
            customdata=ids,
            text=hover,
            hovertemplate="%{text}<extra></extra>",
            marker={
                "size": sizes,
                "color": colors,
                "line": {"color": "white", "width": 1},
                "opacity": 0.95,
            },
        )
    )
    # Edge trace (updated via JS on click)
    fig.add_trace(
        go.Scatter(
            x=[],
            y=[],
            mode="lines",
            name="edges",
            hoverinfo="skip",
            line={"color": COLOR_EDGE, "width": 2},
            showlegend=False,
        )
    )
    fig.update_layout(
        title=f"{base_title}<br><sup>{bc} -- click a particle; press Clear selection below</sup>",
        xaxis={
            "title": "x",
            "range": [-0.02 * L, 1.02 * L],
            "scaleanchor": "y",
            "scaleratio": 1,
            "constrain": "domain",
        },
        yaxis={"title": "y", "range": [-0.02 * L, 1.02 * L]},
        template="plotly_white",
        clickmode="event+select",
        margin={"l": 60, "r": 40, "t": 80, "b": 60},
        legend={"orientation": "h", "y": 1.08},
        annotations=[
            {
                "text": "Click a particle to highlight its Java CIM neighbors",
                "xref": "paper",
                "yref": "paper",
                "x": 0,
                "y": -0.12,
                "showarrow": False,
                "align": "left",
                "font": {"size": 12},
            }
        ],
        updatemenus=[
            {
                "type": "buttons",
                "direction": "right",
                "x": 1,
                "xanchor": "right",
                "y": 1.12,
                "buttons": [
                    {
                        "label": "Clear selection",
                        "method": "skip",
                        "args": [],
                    }
                ],
            }
        ],
    )

    if out_html is None:
        out = Path.cwd() / "neighbor_view.html"
        # Prefer writing next to typical run outputs when available.
        meta = getattr(run, "source", None)
        if meta is not None:
            try:
                src = Path(str(meta))
                out = (src if src.is_dir() else src.parent) / "neighbor_view.html"
            except (OSError, TypeError, ValueError):
                pass
    else:
        out = Path(out_html)
    out.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "ids": ids,
        "xs": xs,
        "ys": ys,
        "adjacency": adjacency,
        "idToIndex": id_to_index,
        "colorSelected": COLOR_SELECTED,
        "colorNeighbor": COLOR_NEIGHBOR,
        "colorOther": COLOR_OTHER,
        "baseTitle": base_title,
        "bc": bc,
    }

    plot_json = fig.to_json()
    html = _neighbor_html_document(plot_json, payload)
    out.write_text(html, encoding="utf-8")
    open_html(out, block=block)
    return out


def _neighbor_html_document(figure_json: str, payload: dict[str, Any]) -> str:
    """Self-contained HTML: Plotly figure + click-to-highlight JS."""
    plotlyjs = get_plotlyjs()
    data_json = json.dumps(payload)
    # figure_json is already JSON text from fig.to_json()
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>CIM neighbor view</title>
  <script type="text/javascript">{plotlyjs}</script>
  <style>
    html, body {{ margin: 0; padding: 0; background: #fafafa; font-family: system-ui, sans-serif; }}
    #info {{
      margin: 8px 16px; padding: 10px 12px; background: #fff; border: 1px solid #ddd;
      border-radius: 8px; font-family: ui-monospace, monospace; white-space: pre-wrap;
    }}
    #graph {{ width: 100vw; height: calc(100vh - 96px); }}
  </style>
</head>
<body>
  <div id="info">Click a particle * Clear selection button resets colors</div>
  <div id="graph"></div>
  <script type="text/javascript">
    const FIGURE = {figure_json};
    const DATA = {data_json};
    const graph = document.getElementById('graph');
    const info = document.getElementById('info');

    function otherColors() {{
      return DATA.ids.map(() => DATA.colorOther);
    }}

    function applySelection(selectedId) {{
      const colors = otherColors();
      const neighbors = DATA.adjacency[String(selectedId)] || [];
      const neighborSet = new Set(neighbors.map(Number));
      for (let i = 0; i < DATA.ids.length; i++) {{
        const pid = DATA.ids[i];
        if (pid === selectedId) colors[i] = DATA.colorSelected;
        else if (neighborSet.has(pid)) colors[i] = DATA.colorNeighbor;
      }}
      const sx = DATA.xs[DATA.idToIndex[selectedId]];
      const sy = DATA.ys[DATA.idToIndex[selectedId]];
      const edgeX = [];
      const edgeY = [];
      for (const nid of neighbors) {{
        const j = DATA.idToIndex[nid];
        if (j === undefined) continue;
        edgeX.push(sx, DATA.xs[j], null);
        edgeY.push(sy, DATA.ys[j], null);
      }}
      const label = neighbors.length
        ? neighbors.join(', ')
        : '(none)';
      info.textContent =
        'selected id: ' + selectedId + '\\n' +
        'neighbors (' + neighbors.length + '): ' + label;
      const title =
        DATA.baseTitle + '<br><sup>' + DATA.bc +
        ' -- selected=' + selectedId + ', neighbors=' + neighbors.length + '</sup>';
      Plotly.restyle(graph, {{'marker.color': [colors]}}, [0]);
      Plotly.restyle(graph, {{x: [edgeX], y: [edgeY]}}, [1]);
      Plotly.relayout(graph, {{title: title}});
    }}

    function clearSelection() {{
      info.textContent = 'Click a particle * Clear selection button resets colors';
      Plotly.restyle(graph, {{'marker.color': [otherColors()]}}, [0]);
      Plotly.restyle(graph, {{x: [[]], y: [[]]}}, [1]);
      Plotly.relayout(graph, {{
        title: DATA.baseTitle + '<br><sup>' + DATA.bc +
               ' -- click a particle; press Clear selection below</sup>'
      }});
    }}

    Plotly.newPlot(graph, FIGURE.data, FIGURE.layout, {{responsive: true, displaylogo: false}})
      .then(() => {{
        graph.on('plotly_click', (ev) => {{
          if (!ev || !ev.points || !ev.points.length) return;
          const pt = ev.points[0];
          if (pt.curveNumber !== 0) return;
          const pid = (pt.customdata !== undefined && pt.customdata !== null)
            ? Number(pt.customdata)
            : Number(DATA.ids[pt.pointIndex]);
          applySelection(pid);
        }});
        graph.on('plotly_buttonclicked', () => clearSelection());
      }});
  </script>
</body>
</html>
"""


def _particle_id(particle: Any) -> int:
    return int(particle.id)
