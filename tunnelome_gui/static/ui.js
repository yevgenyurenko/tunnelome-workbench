import {
  escapeHtml, formatNumber, fullIdentity, identity, memberAnnotation, memberLabels,
  memberLabelsText, memberMoleChain, shortName,
} from './geometry.js';

const byId = id => document.getElementById(id);

export function filteredMembers(state) {
  const { search = '', association = 'all', qc = 'all', structure = 'all', labels = 'all' } = state.filters || {};
  const annotations = state.payload.member_annotations || {};
  const needle = String(search || '').trim().toLowerCase();
  return state.payload.analysis.members.filter(member => {
    if (association !== 'all' && member.association_status !== association) return false;
    if (qc !== 'all' && member.qc.status !== qc) return false;
    if (structure !== 'all' && state.structureAssociations?.[member.tunnel_id] !== structure) return false;
    const labelList = memberLabels(member, annotations);
    if (labels === 'labeled' && !labelList.length) return false;
    if (labels === 'unlabeled' && labelList.length) return false;
    if (labels !== 'all' && labels !== 'labeled' && labels !== 'unlabeled' && !labelList.includes(labels)) return false;
    if (!needle) return true;
    const haystack = [
      member.pdb_id, member.chain_id, member.domain_id, member.tunnel_number, member.tunnel_id,
      member.association_status, member.qc.status, shortName(member), fullIdentity(member),
      memberLabelsText(member, annotations), memberMoleChain(member, annotations) || '',
    ].join(' ').toLowerCase();
    return haystack.includes(needle);
  });
}

export const associationText = member => member.independently_verified ? 'independently verified' : 'curated attested';

export function renderSummary(payload) {
  const { analysis, dataset } = payload;
  const structures = payload.structures.length;
  const verified = analysis.members.filter(member => member.independently_verified).length;
  const attested = analysis.tunnel_count - verified;
  const prepared = dataset.kind === 'prepared';
  const demo = dataset.kind === 'demo' || dataset.kind === 'qc_demo';
  byId('dataset-title').textContent = dataset.kind === 'synthetic'
    ? 'Synthetic benchmark'
    : (dataset.kind === 'cyp3a4' || dataset.kind === 'genuine')
      ? 'CYP3A4 ensemble'
      : (dataset.label || 'Prepared dataset');
  const lead = dataset.kind === 'synthetic'
    ? 'Original non-biological data'
    : demo
      ? (dataset.kind === 'qc_demo'
        ? 'Bundled synthetic QC demonstration · intentional quality-control content'
        : 'Bundled synthetic demonstration')
      : prepared
        ? 'Prepared dataset bundle · SHA256-verified relative paths'
        : 'Genuine authorized local data';
  byId('dataset-subtitle').textContent = `${lead} · ${structures} unique aligned structures · ${verified} verified · ${attested} attested`;
  byId('stat-structures').textContent = structures;
  byId('stat-tunnels').textContent = analysis.tunnel_count;
  byId('stat-points').textContent = analysis.point_count_total.toLocaleString('en-US');
  byId('stat-pairs').textContent = analysis.pairwise_summary.pair_count;
  byId('tunnel-count-label').textContent = `(${analysis.tunnel_count})`;
  byId('frame-name').textContent = analysis.alignment_reference.frame_name;
  const qc = byId('qc-badge');
  qc.textContent = `QC ${analysis.qc.status}`;
  qc.className = `status-badge ${analysis.qc.status}`;
  const association = byId('association-badge');
  association.textContent = `${verified}/${analysis.tunnel_count} verified`;
  association.className = `status-badge ${verified === analysis.tunnel_count ? 'pass' : 'warnings'}`;
  association.title = `${verified} independently verified · ${attested} curated attested`;
}

export function renderTunnelList(state) {
  const all = state.payload.analysis.members;
  const members = filteredMembers(state);
  byId('tunnel-count-label').textContent = members.length === all.length ? `(${all.length})` : `(${members.length} / ${all.length})`;
  const filterCount = byId('filter-count');
  if (filterCount) filterCount.textContent = `${members.length} shown`;
  byId('tunnel-list').innerHTML = members.map(member => {
    const id = member.tunnel_id;
    const visible = state.visibility[id] !== false;
    const association = associationText(member);
    const annotations = state.payload.member_annotations || {};
    const labels = memberLabels(member, annotations);
    const moleChain = memberMoleChain(member, annotations);
    const labelChips = labels.length
      ? `<span class="tunnel-labels">${labels.map(label => `<span class="label-chip" title="Attested external classification label; not biologically verified">${escapeHtml(label)}</span>`).join('')}</span>`
      : '';
    const chainNote = moleChain && moleChain !== member.chain_id
      ? ` · MOLE chain ${escapeHtml(moleChain)}`
      : '';
    return `<div class="tunnel-item ${id === state.selectedId ? 'selected' : ''}" data-tunnel-item="${escapeHtml(id)}" title="${escapeHtml(fullIdentity(member))}">
      <button class="visibility-button ${visible ? '' : 'off'}" data-visibility="${escapeHtml(id)}" aria-label="${visible ? 'Hide' : 'Show'} ${escapeHtml(id)}" aria-pressed="${visible}" title="${visible ? 'Hide' : 'Show'} tunnel">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z"/><circle cx="12" cy="12" r="2.8"/></svg>
      </button>
      <button class="tunnel-select" data-select-tunnel="${escapeHtml(id)}" aria-pressed="${id === state.selectedId}" title="${escapeHtml(fullIdentity(member))}"><span class="color-swatch" style="background:${state.colors[id]}"></span><span class="tunnel-copy"><strong>${escapeHtml(shortName(member))}</strong><small>${formatNumber(member.centerline_length_angstrom)} Å · ${member.point_count} pts · ${escapeHtml(association)}${chainNote}</small>${labelChips}</span></button>
      <span class="tunnel-qc" title="QC ${escapeHtml(member.qc.status)}; ${escapeHtml(association)}">${member.qc.status === 'pass' ? '✓' : '!'}</span>
    </div>`;
  }).join('') || '<p class="muted small empty-filter">No tunnels match the current search or filters.</p>';
}

function metricValue(member, key) {
  if (key === 'bottleneck_radius') return member.bottleneck.radius_source_units;
  if (key === 'bottleneck_arc') return member.bottleneck.geometric_arc_length_angstrom;
  return member[key];
}

export function renderMetrics(state) {
  const { key, direction } = state.sort;
  const members = filteredMembers(state).sort((a, b) => {
    const first = key === 'pdb_id' ? shortName(a) : metricValue(a, key);
    const second = key === 'pdb_id' ? shortName(b) : metricValue(b, key);
    const comparison = typeof first === 'string' ? first.localeCompare(second) : first - second;
    return comparison * direction || a.tunnel_id.localeCompare(b.tunnel_id);
  });
  byId('metrics-body').innerHTML = members.map(member => {
    const id = member.tunnel_id;
    const annotations = state.payload.member_annotations || {};
    return `<tr data-tunnel-row="${escapeHtml(id)}" class="${id === state.selectedId ? 'selected' : ''}" aria-selected="${id === state.selectedId}" tabindex="0" title="${escapeHtml(fullIdentity(member))}">
      <td><span class="table-color" style="background:${state.colors[id]}"></span>${escapeHtml(shortName(member))}</td>
      <td class="numeric">${formatNumber(member.centerline_length_angstrom)}</td>
      <td class="numeric">${formatNumber(member.bottleneck.radius_source_units, 2)}</td>
      <td class="numeric">${formatNumber(member.bottleneck.geometric_arc_length_angstrom)}</td>
      <td>${member.point_count}</td><td><span class="table-qc">${escapeHtml(member.qc.status)}</span></td>
      <td><span class="table-label">${escapeHtml(memberLabelsText(member, annotations))}</span></td>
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
  const item = identity(member);
  byId('viewer-selection').textContent = name;
  byId('viewer-selection').title = fullIdentity(member);
  byId('selected-title').textContent = name;
  byId('selected-title').title = fullIdentity(member);
  byId('selected-color').style.background = state.colors[member.tunnel_id];
  const annotations = state.payload.member_annotations || {};
  const annotation = memberAnnotation(member, annotations);
  const labelEntries = Array.isArray(annotation.classification_labels) ? annotation.classification_labels : [];
  const classificationText = labelEntries.length
    ? labelEntries.map(label => (label.meaning ? `${label.label} — ${label.meaning}` : String(label.label))).join('; ')
    : '— (no external classification label)';
  const moleChain = memberMoleChain(member, annotations);
  const details = [
    ['Structure', `${item.structure} · chain ${item.chain}`],
    ['Domain', item.domain],
    ['Tunnel', `${item.tunnel} · ${item.tunnelId}`],
    ['Length', `${formatNumber(member.centerline_length_angstrom)} Å`],
    ['Bottleneck', `${formatNumber(member.bottleneck.radius_source_units, 2)} source units · point ${member.bottleneck.point_index}`],
    ['Association', associationText(member)],
    ['QC', `${member.qc.status} · ${member.qc.warning_count} warnings`],
    ['Classification', classificationText],
  ];
  if (moleChain && moleChain !== member.chain_id) {
    details.push(['MOLE subset chain', `${moleChain} (declared subset chain; domain chain ${item.chain})`]);
  }
  details.push(['Selected via', state.selectionSource || 'interface']);
  byId('selected-details').innerHTML = details
    .map(([term, value]) => `<div><dt>${escapeHtml(term)}</dt><dd title="${escapeHtml(value)}">${escapeHtml(value)}</dd></div>`)
    .join('');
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
