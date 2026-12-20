import { escapeHtml, formatNumber, shortName } from './geometry.js';

const byId = id => document.getElementById(id);

export function renderSummary(payload) {
  const { analysis, dataset } = payload;
  byId('dataset-title').textContent = dataset.kind === 'synthetic' ? 'Synthetic benchmark' : 'CYP3A4 ensemble';
  byId('dataset-subtitle').textContent = dataset.kind === 'synthetic'
    ? 'Original non-biological data · 2 aligned structures'
    : 'Genuine authorized local data · 5 aligned structures';
  byId('stat-tunnels').textContent = analysis.tunnel_count;
  byId('stat-points').textContent = analysis.point_count_total.toLocaleString('en-US');
  byId('stat-pairs').textContent = analysis.pairwise_summary.pair_count;
  byId('tunnel-count-label').textContent = `(${analysis.tunnel_count})`;
  byId('frame-name').textContent = analysis.alignment_reference.frame_name;
  const qc = byId('qc-badge');
  qc.textContent = `QC ${analysis.qc.status}`;
  qc.className = `status-badge ${analysis.qc.status}`;
  const verified = analysis.association_summary.independently_verified_count;
  const association = byId('association-badge');
  association.textContent = `${verified}/${analysis.tunnel_count} verified`;
  association.className = `status-badge ${verified === analysis.tunnel_count ? 'pass' : 'warnings'}`;
}

export function renderTunnelList(state) {
  byId('tunnel-list').innerHTML = state.payload.analysis.members.map(member => {
    const id = member.tunnel_id;
    const visible = state.visibility[id] !== false;
    return `<div class="tunnel-item ${id === state.selectedId ? 'selected' : ''}" data-tunnel-item="${escapeHtml(id)}">
      <button class="visibility-button ${visible ? '' : 'off'}" data-visibility="${escapeHtml(id)}" aria-label="${visible ? 'Hide' : 'Show'} ${escapeHtml(id)}" aria-pressed="${visible}" title="${visible ? 'Hide' : 'Show'} tunnel">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z"/><circle cx="12" cy="12" r="2.8"/></svg>
      </button>
      <button class="tunnel-select" data-select-tunnel="${escapeHtml(id)}" aria-pressed="${id === state.selectedId}"><span class="color-swatch" style="background:${state.colors[id]}"></span><span class="tunnel-copy"><strong>${escapeHtml(shortName(member))}</strong><small>${formatNumber(member.centerline_length_angstrom)} Å · ${member.point_count} points</small></span></button>
      <span class="tunnel-qc" title="QC ${escapeHtml(member.qc.status)}">${member.qc.status === 'pass' ? '✓' : '!'}</span>
    </div>`;
  }).join('');
}

function metricValue(member, key) {
  if (key === 'bottleneck_radius') return member.bottleneck.radius_source_units;
  if (key === 'bottleneck_arc') return member.bottleneck.geometric_arc_length_angstrom;
  return member[key];
}

export function renderMetrics(state) {
  const { key, direction } = state.sort;
  const members = [...state.payload.analysis.members].sort((a, b) => {
    const first = metricValue(a, key);
    const second = metricValue(b, key);
    const comparison = typeof first === 'string' ? first.localeCompare(second) : first - second;
    return comparison * direction || a.tunnel_id.localeCompare(b.tunnel_id);
  });
  byId('metrics-body').innerHTML = members.map(member => {
    const id = member.tunnel_id;
    return `<tr data-tunnel-row="${escapeHtml(id)}" class="${id === state.selectedId ? 'selected' : ''}" aria-selected="${id === state.selectedId}" tabindex="0">
      <td><span class="table-color" style="background:${state.colors[id]}"></span>${escapeHtml(shortName(member))}</td>
      <td class="numeric">${formatNumber(member.centerline_length_angstrom)}</td>
      <td class="numeric">${formatNumber(member.bottleneck.radius_source_units, 2)}</td>
      <td class="numeric">${formatNumber(member.bottleneck.geometric_arc_length_angstrom)}</td>
      <td>${member.point_count}</td><td><span class="table-qc">${escapeHtml(member.qc.status)}</span></td>
    </tr>`;
  }).join('');
  document.querySelectorAll('#metrics-table th').forEach(header => header.removeAttribute('aria-sort'));
  const active = document.querySelector(`[data-sort="${key}"]`);
  if (active) active.closest('th').setAttribute('aria-sort', direction === 1 ? 'ascending' : 'descending');
}

export function renderSelected(state) {
  const member = state.payload?.analysis.members.find(item => item.tunnel_id === state.selectedId);
  if (!member) return;
  const name = shortName(member);
  byId('viewer-selection').textContent = name;
  byId('selected-title').textContent = name;
  byId('selected-color').style.background = state.colors[member.tunnel_id];
  byId('selected-details').innerHTML = [
    ['Domain', member.domain_id],
    ['Length', `${formatNumber(member.centerline_length_angstrom)} Å`],
    ['Bottleneck', `${formatNumber(member.bottleneck.radius_source_units, 2)} source units · point ${member.bottleneck.point_index}`],
    ['Association', member.association_status.replaceAll('_', ' ')],
    ['QC', `${member.qc.status} · ${member.qc.warning_count} warnings`],
    ['Selected via', state.selectionSource || 'interface'],
  ].map(([term, value]) => `<div><dt>${escapeHtml(term)}</dt><dd title="${escapeHtml(value)}">${escapeHtml(value)}</dd></div>`).join('');
  byId('open-provenance').disabled = false;
  document.querySelectorAll('[data-tunnel-item]').forEach(element => {
    const selected = element.dataset.tunnelItem === member.tunnel_id;
    element.classList.toggle('selected', selected);
    element.querySelector('[data-select-tunnel]').setAttribute('aria-pressed', String(selected));
  });
  document.querySelectorAll('[data-tunnel-row]').forEach(element => {
    const selected = element.dataset.tunnelRow === member.tunnel_id;
    element.classList.toggle('selected', selected);
    element.setAttribute('aria-selected', String(selected));
  });
}
