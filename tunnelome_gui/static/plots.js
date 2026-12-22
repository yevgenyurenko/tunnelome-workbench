import { formatNumber, fullIdentity, shortName } from './geometry.js';

const CONFIG = {
  displaylogo: false, responsive: false, scrollZoom: true,
  modeBarButtonsToRemove: ['lasso2d', 'select2d'],
  toImageButtonOptions: { format: 'png', scale: 2 },
};
const FONT = { family: 'Inter, Segoe UI, Arial, sans-serif', size: 10, color: '#536872' };

export async function renderRadiusPlot(element, members, colors, visibility, selectedId, onSelect) {
  if (!window.Plotly) throw new Error('Plotly.js did not load. Check the vendored distribution and reload.');
  const traces = [];
  const shapes = [];
  for (const member of members) {
    const id = member.tunnel_id;
    const selected = id === selectedId;
    const visible = visibility[id] !== false;
    const label = fullIdentity(member);
    const customdata = member.points.map(point => [id, shortName(member), point.index, label]);
    traces.push({
      type: 'scatter', mode: 'lines', name: shortName(member), legendgroup: id,
      x: member.points.map(point => point.geometric_arc_length),
      y: member.points.map(point => point.radius), customdata,
      line: { color: colors[id], width: selected ? 3.4 : 1.9 },
      opacity: selected ? 1 : 0.72, visible,
      hovertemplate: '<b>%{customdata[3]}</b><br>Point %{customdata[2]}<br>Arc length %{x:.6f} Å<br>Radius %{y:.4f} source units<extra></extra>',
    });
    const point = member.points[member.bottleneck.point_index];
    traces.push({
      type: 'scatter', mode: 'markers', name: `${shortName(member)} bottleneck`, legendgroup: id,
      x: [member.bottleneck.geometric_arc_length_angstrom], y: [member.bottleneck.radius_source_units],
      customdata: [[id, shortName(member), member.bottleneck.point_index, label]], showlegend: false, visible,
      marker: { color: colors[id], size: selected ? 11 : 8, symbol: 'diamond', line: { color: '#fff', width: 1.2 } },
      hovertemplate: '<b>%{customdata[3]} · bottleneck</b><br>Point %{customdata[2]}<br>Arc length %{x:.6f} Å<br>Radius %{y:.4f} source units<extra></extra>',
    });
    if (visible) shapes.push({
      type: 'line', x0: member.bottleneck.geometric_arc_length_angstrom,
      x1: member.bottleneck.geometric_arc_length_angstrom, y0: 0, y1: 1, yref: 'paper',
      line: { color: colors[id], width: 0.8, dash: 'dot' }, opacity: 0.42,
    });
  }
  const layout = {
    font: FONT, paper_bgcolor: '#fff', plot_bgcolor: '#fff', showlegend: false, shapes,
    margin: { l: 50, r: 12, t: 14, b: 42 }, hovermode: 'closest',
    xaxis: { title: { text: 'Geometric arc length (Å)', font: { size: 10 } }, gridcolor: '#edf1f2', zeroline: false, fixedrange: false },
    yaxis: { title: { text: 'Radius (source units)', font: { size: 10 } }, gridcolor: '#e6edef', zeroline: false, rangemode: 'tozero' },
  };
  await window.Plotly.react(element, traces, layout, CONFIG);
  element.removeAllListeners('plotly_click');
  element.on('plotly_click', event => {
    const id = event.points?.[0]?.customdata?.[0];
    if (id) onSelect(id, 'radius plot', event.points[0]);
  });
}

export async function renderHeatmap(element, analysis, colors, selectedId, onPair) {
  const pairwise = analysis.pairwise_similarity;
  const ids = pairwise.tunnel_order;
  const members = new Map(analysis.members.map(member => [member.tunnel_id, member]));
  const labels = ids.map(id => shortName(members.get(id)));
  const selectedIndex = Math.max(0, ids.indexOf(selectedId));
  const customdata = ids.map(row => ids.map(column => [
    row, column, shortName(members.get(row)), shortName(members.get(column)),
  ]));
  const trace = {
    type: 'heatmap', x: labels, y: labels, z: pairwise.symmetric_distance_matrix,
    customdata, zmin: 0, colorbar: { title: { text: 'Å', side: 'top' }, thickness: 9, len: 0.75, tickfont: { size: 9 } },
    colorscale: [[0, '#163f4b'], [0.45, '#3b9f96'], [0.75, '#a8d5bc'], [1, '#f2d18a']],
    texttemplate: ids.length > 30 ? '' : (ids.length > 3 ? '%{z:.1f}' : '%{z:.2f}'),
    textfont: { size: ids.length > 3 ? 8 : 9, color: '#fff' },
    hovertemplate: '<b>%{customdata[2]} ↔ %{customdata[3]}</b><br>Tunnel IDs: %{customdata[0]} ↔ %{customdata[1]}<br>Symmetric Hausdorff distance<br>%{z:.9f} Å<extra></extra>',
  };
  const common = { fillcolor: 'rgba(255,255,255,0.04)', line: { color: colors[selectedId] || '#20b8aa', width: 3 }, layer: 'above' };
  const shapes = [
    { ...common, type: 'rect', x0: selectedIndex - 0.5, x1: selectedIndex + 0.5, y0: -0.5, y1: ids.length - 0.5 },
    { ...common, type: 'rect', x0: -0.5, x1: ids.length - 0.5, y0: selectedIndex - 0.5, y1: selectedIndex + 0.5 },
  ];
  const compact = (element.clientHeight || 205) < 160;
  const margin = compact ? { l: 54, r: 10, t: 6, b: 44 } : { l: 62, r: 13, t: 9, b: 63 };
  const availableWidth = Math.max((element.clientWidth || 375) - margin.l - margin.r, 40);
  const availableHeight = Math.max((element.clientHeight || 205) - margin.t - margin.b, 40);
  const side = Math.max(Math.min(availableWidth, availableHeight), 20);
  const xFraction = Math.min(1, side / availableWidth);
  const yFraction = Math.min(1, side / availableHeight);
  const centered = fraction => [(1 - fraction) / 2, 1 - (1 - fraction) / 2];
  const layout = {
    font: FONT, paper_bgcolor: '#fff', margin, shapes,
    xaxis: { side: 'bottom', tickangle: -35, tickfont: { size: ids.length > 30 ? 7 : 9 }, fixedrange: true, domain: centered(xFraction) },
    yaxis: { autorange: 'reversed', tickfont: { size: ids.length > 30 ? 7 : 9 }, fixedrange: true, domain: centered(yFraction) },
  };
  await window.Plotly.react(element, [trace], layout, CONFIG);
  element.removeAllListeners('plotly_click');
  element.on('plotly_click', event => {
    const point = event.points?.[0];
    if (!point) return;
    const [rowId, columnId] = point.customdata;
    const pair = pairwise.pairs.find(item => (item.tunnel_a === rowId && item.tunnel_b === columnId) || (item.tunnel_a === columnId && item.tunnel_b === rowId));
    const result = {
      rowId, columnId, distance: point.z,
      tolerance: pairwise.absolute_tolerance_angstrom,
      equivalent: rowId === columnId ? true : pair?.geometrically_equivalent,
    };
    onPair(columnId, result);
  });
}

export function pairDescription(result) {
  return `${result.rowId} ↔ ${result.columnId}: ${formatNumber(result.distance, 6)} Å · ${result.equivalent ? 'covered' : 'not covered'} at ${formatNumber(result.tolerance, 2)} Å`;
}
