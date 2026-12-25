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
  const compact = (element.clientHeight || 205) < 160;
  const margin = compact ? { l: 54, r: 10, t: 6, b: 44 } : { l: 62, r: 13, t: 9, b: 63 };
  const availableWidth = Math.max((element.clientWidth || 375) - margin.l - margin.r, 40);
  const availableHeight = Math.max((element.clientHeight || 205) - margin.t - margin.b, 40);
  // Task 14A-P-FIX: a vertical colorbar whose unit title sits above it needs a plot area of about
  // 51 px or more. The compact layout (short browser window) gives the heatmap a 90 px container,
  // i.e. a 40 px plot area; Plotly 2.35.3 then derives an inverted colorbar axis domain and aborts
  // the whole figure with "Something went wrong with axis scaling". Placing the same unit title to
  // the right of the colour bar renders correctly in that container; taller layouts are unchanged.
  const colorbarTitleSide = availableHeight >= 60 ? 'top' : 'right';
  const trace = {
    type: 'heatmap', x: labels, y: labels, z: pairwise.symmetric_distance_matrix,
    customdata, zmin: 0,
    colorbar: { title: { text: 'Å', side: colorbarTitleSide }, thickness: 9, len: 0.75, tickfont: { size: 9 } },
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
  const side = Math.max(Math.min(availableWidth, availableHeight), 20);
  const xFraction = Math.min(1, side / availableWidth);
  const yFraction = Math.min(1, side / availableHeight);
  const centered = fraction => [(1 - fraction) / 2, 1 - (1 - fraction) / 2];
  const layout = {
    font: FONT, paper_bgcolor: '#fff', margin, shapes,
    xaxis: { side: 'bottom', tickangle: -35, tickfont: { size: ids.length > 30 ? 7 : 9 }, fixedrange: true, domain: centered(xFraction) },
    yaxis: { autorange: 'reversed', tickfont: { size: ids.length > 30 ? 7 : 9 }, fixedrange: true, domain: centered(yFraction) },
  };
  // Task 14A-P-FIX: a figure left in this element by a previous render keeps internal colorbar
  // and axis state that leaks into the next layout when the panel changes height (compact 90 px
  // <-> standard 165 px), aborting the update with "Something went wrong with axis scaling".
  // Start from a clean figure so every layout renders exactly like a fresh page.
  if (element.data) window.Plotly.purge(element);
  await window.Plotly.react(element, [trace], layout, CONFIG);
  element.removeAllListeners('plotly_click');
  element.on('plotly_click', event => {
    const point = event.points?.[0];
    if (!point) return;
    const [rowId, columnId] = point.customdata;
    const pair = pairwise.pairs.find(item => (item.tunnel_a === rowId && item.tunnel_b === columnId) || (item.tunnel_a === columnId && item.tunnel_b === rowId));
    const result = {
      rowId, columnId, distance: point.z,
      tolerance: pair?.effective_tolerance_angstrom ?? pairwise.absolute_tolerance_angstrom,
      absoluteTolerance: pairwise.absolute_tolerance_angstrom,
      relativeTolerance: pairwise.relative_tolerance,
      isSelf: rowId === columnId,
      equivalent: rowId === columnId ? true : pair?.geometrically_equivalent,
    };
    onPair(columnId, result);
  });
}

export function pairDescription(result) {
  const relativeNote = !result.isSelf && result.relativeTolerance > 0
    ? ` effective (absolute ${formatNumber(result.absoluteTolerance, 2)} Å + relative ${formatNumber(result.relativeTolerance, 3)})`
    : '';
  return `${result.rowId} ↔ ${result.columnId}: ${formatNumber(result.distance, 6)} Å · ${result.equivalent ? 'covered' : 'not covered'} at ${formatNumber(result.tolerance, 2)} Å${relativeNote}`;
}

export const PC_MISSING_COLOR = '#87949a';
const PC_DIVERGING = ['#2855a6', '#7ba7d7', '#f5f6f4', '#e6a35c', '#a43c35'];
const PC_SEQUENTIAL = ['#e4f3ef', '#9bd2c6', '#42a496', '#087f7a', '#104c55'];

export function propertyDomain(values, kind = 'sequential') {
  const finite = values.filter(value => Number.isFinite(value));
  if (!finite.length) return null;
  let min = Math.min(...finite), max = Math.max(...finite);
  if (kind === 'diverging' && min < 0 && max > 0) {
    const extent = Math.max(Math.abs(min), Math.abs(max));
    min = -extent; max = extent;
  }
  if (min === max) {
    const delta = Math.abs(min || 1) * 0.05;
    min -= delta; max += delta;
  }
  return { min, max, actualMin: Math.min(...finite), actualMax: Math.max(...finite), kind };
}

export function propertyColor(value, domain) {
  if (!domain || !Number.isFinite(value)) return PC_MISSING_COLOR;
  const palette = domain.kind === 'diverging' ? PC_DIVERGING : PC_SEQUENTIAL;
  const fraction = Math.max(0, Math.min(1, (value - domain.min) / (domain.max - domain.min)));
  const scaled = fraction * (palette.length - 1);
  const lower = Math.floor(scaled), upper = Math.min(palette.length - 1, lower + 1);
  const mix = scaled - lower;
  const rgb = palette[lower].slice(1).match(/.{2}/g).map((token, index) => {
    const a = parseInt(token, 16), b = parseInt(palette[upper].slice(1 + index * 2, 3 + index * 2), 16);
    return Math.round(a + (b - a) * mix).toString(16).padStart(2, '0');
  });
  return `#${rgb.join('')}`;
}

function layerCustomdata(layer) {
  const value = layer.value;
  return [layer.layer_id, layer.source_index, value.raw ?? '—',
    value.source_precision?.decimal_places ?? '—', value.missing_reason || 'available',
    layer.residues.map(item => item.raw).join(' | ') || 'none',
    layer.geometry.StartDistance.raw, layer.geometry.EndDistance.raw];
}

const LAYER_HOVER = '<b>Layer %{customdata[1]}</b> · %{customdata[0]}<br>Source interval [%{customdata[6]}, %{customdata[7]}) _source_units<br>Raw value %{customdata[2]} · precision %{customdata[3]} dp<br>Status %{customdata[4]}<br>Residues: %{customdata[5]}<extra></extra>';

export async function renderLayerPropertyPlot(element, payload, scalar, selectedLayerId, onSelect) {
  if (!window.Plotly) throw new Error('Plotly.js did not load. Check the vendored distribution and reload.');
  const available = payload.layers.filter(layer => Number.isFinite(layer.value.value));
  const missing = payload.layers.filter(layer => !Number.isFinite(layer.value.value));
  const domain = propertyDomain(available.map(layer => layer.value.value), payload.property.legend_scale);
  const x = [], y = [], customdata = [];
  for (const layer of available) {
    const start = layer.geometry.StartDistance.value, end = layer.geometry.EndDistance.value;
    const data = layerCustomdata(layer);
    x.push(start, end, null); y.push(layer.value.value, layer.value.value, null);
    customdata.push(data, data, null);
  }
  const colorscale = payload.property.legend_scale === 'diverging'
    ? [[0, '#2855a6'], [0.25, '#7ba7d7'], [0.5, '#f5f6f4'], [0.75, '#e6a35c'], [1, '#a43c35']]
    : [[0, '#e4f3ef'], [0.25, '#9bd2c6'], [0.5, '#42a496'], [0.75, '#087f7a'], [1, '#104c55']];
  const traces = [{
    type: 'scatter', mode: 'lines', x, y, customdata, name: 'Source intervals',
    line: { color: '#287f7b', width: 2 }, connectgaps: false, hovertemplate: LAYER_HOVER,
  }];
  if (available.length) {
    traces.push({
      type: 'scatter', mode: 'markers', name: payload.property.name,
      x: available.map(layer => (layer.geometry.StartDistance.value + layer.geometry.EndDistance.value) / 2),
      y: available.map(layer => layer.value.value), customdata: available.map(layerCustomdata),
      marker: {
        color: available.map(layer => layer.value.value), colorscale,
        cmin: domain.min, cmax: domain.max, size: available.map(layer => layer.zero_length ? 10 : 7),
        symbol: available.map(layer => layer.zero_length ? 'diamond' : 'circle'),
        line: { color: '#102d3a', width: 1.6 },
        colorbar: { title: { text: payload.property.name, side: 'top' }, thickness: 10, len: 0.72, tickfont: { size: 9 } },
      }, hovertemplate: LAYER_HOVER,
    });
  }
  if (missing.length) traces.push({
    type: 'scatter', mode: 'markers', name: 'Unavailable (not zero)', yaxis: 'y2',
    x: missing.map(layer => (layer.geometry.StartDistance.value + layer.geometry.EndDistance.value) / 2),
    y: missing.map(() => 0.5), customdata: missing.map(layerCustomdata),
    marker: { color: PC_MISSING_COLOR, size: 10, symbol: 'x-thin', line: { width: 2 } },
    hovertemplate: LAYER_HOVER,
  });
  const unmapped = (scalar?.points || []).filter(point => point.mapping_missing_reason);
  if (unmapped.length) traces.push({
    type: 'scatter', mode: 'markers', name: 'Unmapped / tail', yaxis: 'y2',
    x: unmapped.map(point => point.source_distance.value), y: unmapped.map(() => 0.5),
    customdata: unmapped.map(point => [point.point_id, point.source_index, '—', '—', point.mapping_missing_reason,
      'not a fabricated layer', point.source_distance.raw, point.source_distance.raw]),
    marker: { color: '#b26624', size: 9, symbol: 'triangle-down' }, hovertemplate: LAYER_HOVER,
  });
  const shapes = [];
  for (const layer of payload.layers) {
    if (layer.flags.Bottleneck.effective_value) shapes.push({
      type: 'line', x0: layer.geometry.StartDistance.value, x1: layer.geometry.StartDistance.value,
      y0: 0, y1: 1, yref: 'paper', line: { color: '#6941a5', width: 1.2, dash: 'dot' },
    });
  }
  for (const point of scalar?.points || []) {
    if (point.workbench_bottleneck) shapes.push({
      type: 'line', x0: point.source_distance.value, x1: point.source_distance.value,
      y0: 0, y1: 1, yref: 'paper', line: { color: '#d78b28', width: 1.5, dash: 'dashdot' },
    });
  }
  const selected = payload.layers.find(layer => layer.layer_id === selectedLayerId);
  if (selected) {
    const start = selected.geometry.StartDistance.value, end = selected.geometry.EndDistance.value;
    shapes.push(selected.zero_length ? {
      type: 'line', x0: start, x1: end, y0: 0, y1: 1, yref: 'paper',
      line: { color: '#102d3a', width: 2.5 },
    } : {
      type: 'rect', x0: start, x1: end, y0: 0, y1: 1, yref: 'paper',
      fillcolor: 'rgba(8,127,122,.09)', line: { color: '#087f7a', width: 1.4 }, layer: 'below',
    });
  }
  const layout = {
    font: FONT, paper_bgcolor: '#fff', plot_bgcolor: '#fff', showlegend: Boolean(missing.length || unmapped.length),
    legend: { orientation: 'h', x: 0, y: 1.12, font: { size: 9 } }, shapes,
    margin: { l: 64, r: 68, t: 24, b: 54 }, hovermode: 'closest',
    xaxis: { title: { text: 'MOLE source Distance (_source_units)', font: { size: 10 } }, gridcolor: '#edf1f2', zeroline: false },
    yaxis: { title: { text: `${payload.property.name} · ${payload.property.unit}`, font: { size: 9 } },
      gridcolor: '#e6edef', zeroline: false, domain: [0, 0.9] },
    yaxis2: { visible: false, range: [0, 1], overlaying: 'y', domain: [0.93, 1] },
  };
  await window.Plotly.react(element, traces, layout, CONFIG);
  element.removeAllListeners('plotly_click');
  element.on('plotly_click', event => {
    const layerId = event.points?.[0]?.customdata?.[0];
    if (layerId && payload.layers.some(layer => layer.layer_id === layerId)) onSelect(layerId, 'layer property plot');
  });
}
