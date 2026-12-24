import { TUNNEL_COLORS, escapeHtml } from './geometry.js';
import { MolecularViewport } from './viewer.js';
import { pairDescription, renderHeatmap, renderRadiusPlot } from './plots.js';
import { filteredMembers, renderMetrics, renderSelected, renderSummary, renderTunnelList } from './ui.js';
import { closeDialog, showDatasetQc, showHelp, showProvenance } from './provenance.js';
import { PhysicochemistryWorkspace } from './physicochemistry.js';

const $ = id => document.getElementById(id);
const EXPORT_LABELS = {
  'comparative_analysis.json': 'JSON',
  'tunnel_metrics.csv': 'metrics CSV',
  'radius_profiles.csv': 'profiles CSV',
  'pairwise_similarity.csv': 'pairs CSV',
  'pairwise_distance_matrix.csv': 'distance CSV',
  'pairwise_equivalence_matrix.csv': 'equivalence CSV',
};
const state = {
  catalog: null, payload: null, selectedId: null, selectionSource: null,
  visibility: {}, colors: {}, sort: { key: 'pdb_id', direction: 1 },
  filters: { search: '', association: 'all', qc: 'all', structure: 'all', labels: 'all' },
  tolerance: { absolute: 2.0, relative: 0.0 },
  annotations: {}, bundle: null,
  structureById: new Map(), structureAssociations: {}, structureCache: new Map(),
  loading: false, plotQueue: Promise.resolve(), viewer: null,
  physicochemistry: null, refreshLegacyPlots: null,
};
state.viewer = new MolecularViewport($('molstar-viewport'), (id, source, details) => selectTunnel(id, source, true, details));
state.refreshLegacyPlots = () => refreshPlots();
state.physicochemistry = new PhysicochemistryWorkspace(state, fetchJson, showNotice);

async function fetchJson(url) {
  const response = await fetch(url, { cache: 'no-store' });
  let body;
  try { body = await response.json(); } catch { throw new Error(`Local server returned an invalid response (${response.status}). Restart the application and retry.`); }
  if (!response.ok) throw new Error(body.error || `Request failed with HTTP ${response.status}.`);
  return body;
}
function showNotice(title, message, error = false) {
  $('notice-title').textContent = title;
  $('notice-message').textContent = message;
  $('notice').classList.toggle('error', error);
  $('notice').hidden = false;
}
function hideNotice() { $('notice').hidden = true; }

function datasetUrl(id, tolerance = null) {
  if (!tolerance) return `/api/datasets/${encodeURIComponent(id)}`;
  const params = new URLSearchParams({
    absolute_tolerance: String(tolerance.absolute),
    relative_tolerance: String(tolerance.relative),
  });
  return `/api/datasets/${encodeURIComponent(id)}?${params.toString()}`;
}

function fetchStructure(structureId) {
  const datasetId = state.payload.dataset.id;
  const key = `${datasetId}:${structureId}`;
  if (!state.structureCache.has(key)) {
    const promise = fetchJson(`/api/datasets/${encodeURIComponent(datasetId)}/structures/${encodeURIComponent(structureId)}`)
      .then(structure => {
        const metadata = state.structureById.get(structureId);
        if (!metadata || structure.sha256 !== metadata.sha256) {
          throw new Error(`Aligned structure hash mismatch for ${structureId}. Reload the dataset.`);
        }
        return structure;
      })
      .catch(error => {
        state.structureCache.delete(key);
        throw error;
      });
    state.structureCache.set(key, promise);
  }
  return state.structureCache.get(key);
}

function populateStructureFilter() {
  const select = $('filter-structure');
  if (!select) return;
  const previous = state.filters.structure;
  const options = state.payload.structures.map(structure => {
    const chains = structure.chain_ids.join(',');
    return `<option value="${escapeHtml(structure.structure_id)}">${escapeHtml(structure.structure_id)}·${escapeHtml(chains)} (${structure.tunnel_count})</option>`;
  }).join('');
  select.innerHTML = `<option value="all">All (${state.payload.structures.length})</option>${options}`;
  select.value = previous !== 'all' && state.structureById.has(previous) ? previous : 'all';
  state.filters.structure = select.value;
}

function populateLabelFilter() {
  const select = $('filter-labels');
  if (!select) return;
  const previous = state.filters.labels || 'all';
  const labels = new Set();
  for (const entry of Object.values(state.annotations || {})) {
    const list = Array.isArray(entry.classification_labels) ? entry.classification_labels : [];
    for (const label of list) if (label && label.label) labels.add(String(label.label));
  }
  const options = [...labels].sort().map(label => `<option value="${escapeHtml(label)}">Label ${escapeHtml(label)}</option>`).join('');
  select.innerHTML = `<option value="all">All labels</option><option value="labeled">Labeled</option><option value="unlabeled">Unlabeled</option>${options}`;
  select.value = previous !== 'all' && previous !== 'labeled' && previous !== 'unlabeled' && !labels.has(previous) ? 'all' : previous;
  state.filters.labels = select.value;
}

function syncToleranceInputs() {
  const { absolute, relative } = state.tolerance;
  $('tol-absolute').value = String(absolute);
  $('tol-relative').value = String(relative);
  const note = $('tolerance-note');
  const defaults = absolute === 2 && relative === 0;
  note.textContent = defaults
    ? 'Defaults: 2.0 Å absolute · 0.0 relative (dimensionless).'
    : 'Active: ' + absolute + ' Å absolute · ' + relative + ' relative. Relative tolerance scales by stored MOLE distance in unverified source units.';
  note.title = defaults ? '' : 'Nonzero relative tolerance is caveated until upstream MOLE distance units are confirmed.';
}

function populateExportLinks() {
  const container = $('export-links');
  if (!container || !state.payload) return;
  const datasetId = state.payload.dataset.id;
  const params = new URLSearchParams({
    absolute_tolerance: String(state.tolerance.absolute),
    relative_tolerance: String(state.tolerance.relative),
  });
  const documents = state.payload.exports?.documents || Object.keys(EXPORT_LABELS);
  container.innerHTML = documents.map(name => {
    const href = `/api/datasets/${encodeURIComponent(datasetId)}/exports/${encodeURIComponent(name)}?${params.toString()}`;
    const label = EXPORT_LABELS[name] || name;
    return `<a class="export-link" href="${escapeHtml(href)}" download="${escapeHtml(name)}" title="${escapeHtml(name)} (byte-identical core export)">${escapeHtml(label)}</a>`;
  }).join('');
  $('open-qc').disabled = false;
}

function refreshFilteredViews() {
  if (!state.payload) return;
  renderTunnelList(state);
  renderMetrics(state);
}
function populateCatalog(selectedId = 'synthetic') {
  const options = state.catalog.datasets.map(item => {
    const option = document.createElement('option');
    option.value = String(item.id);
    option.textContent = `${item.label}${item.available ? '' : ' — setup required'}`;
    return option;
  });
  $('dataset-select').replaceChildren(...options);
  const ids = state.catalog.datasets.map(item => item.id);
  $('dataset-select').value = ids.includes(selectedId) ? selectedId : 'synthetic';
  const genuine = state.catalog.datasets.find(item => item.id === 'cyp3a4');
  const hint = $('genuine-setup-hint');
  if (hint) {
    if (genuine && !genuine.available) {
      hint.textContent = 'Genuine CYP3A4 data is not bundled. Launch with --cyp3a4-root <extracted Task 06 folder> to enable it locally (see ? Help).';
      hint.hidden = false;
    } else {
      hint.textContent = '';
      hint.hidden = true;
    }
  }
}
function setLoading(loading) {
  state.loading = loading;
  $('workspace').setAttribute('aria-busy', String(loading));
  $('load-dataset').disabled = loading;
  $('dataset-select').disabled = loading;
  $('load-dataset').textContent = loading ? 'Loading…' : 'Reload dataset';
  $('viewer-loading').hidden = !loading;
}

async function loadDataset(id, options = {}) {
  if (state.loading) return;
  setLoading(true);
  hideNotice();
  try {
    const requestedTolerance = options.tolerance || null;
    const payload = await fetchJson(datasetUrl(id, requestedTolerance));
    const previousSelected = options.keepSelection ? state.selectedId : null;
    state.payload = payload;
    state.annotations = payload.member_annotations || {};
    state.bundle = payload.bundle || null;
    state.structureById = new Map((payload.structures || []).map(structure => [structure.structure_id, structure]));
    state.structureAssociations = payload.structure_associations || {};
    state.structureCache = new Map();
    if (!options.preserveFilters) {
      state.filters = { search: '', association: 'all', qc: 'all', structure: 'all', labels: 'all' };
    }
    state.colors = Object.fromEntries(payload.analysis.members.map((member, index) => [member.tunnel_id, TUNNEL_COLORS[index % TUNNEL_COLORS.length]]));
    state.visibility = Object.fromEntries(payload.analysis.members.map(member => [member.tunnel_id, true]));
    state.physicochemistry.reset(payload, options.keepSelection);
    state.selectedId = previousSelected && payload.analysis.members.some(member => member.tunnel_id === previousSelected)
      ? previousSelected
      : payload.analysis.members[0].tunnel_id;
    state.selectionSource = options.keepSelection ? state.selectionSource : 'dataset';
    state.sort = { key: 'pdb_id', direction: 1 };
    state.tolerance = {
      absolute: payload.analysis.analysis_configuration.absolute_tolerance_angstrom,
      relative: payload.analysis.analysis_configuration.relative_tolerance,
    };
    $('search-input').value = state.filters.search || '';
    $('filter-association').value = state.filters.association || 'all';
    $('filter-qc').value = state.filters.qc || 'all';
    populateStructureFilter();
    populateLabelFilter();
    syncToleranceInputs();
    populateExportLinks();
    renderSummary(payload);
    renderTunnelList(state);
    renderMetrics(state);
    renderSelected(state);
    await state.viewer.load(payload, state.colors, {
      getStructure: fetchStructure,
      selectedId: state.selectedId,
      onStructureLoaded: () => applyVisibility(false),
      onStructureError: error => showNotice('3D structure loading error', error.message, true),
    });
    applyVisibility(false);
    await state.viewer.select(state.selectedId);
    await refreshPlots();
    await state.physicochemistry.selectTunnel(state.selectedId);
    $('pair-readout').textContent = 'Select a cell to inspect a pair.';
  } catch (error) {
    showNotice('Could not load dataset', `${error.message} No partial dataset was substituted.`, true);
    if (!state.payload) $('dataset-title').textContent = 'Dataset unavailable';
  } finally {
    setLoading(false);
  }
}

async function openPreparedDataset(path) {
  const status = $('open-bundle-status');
  if (status) status.textContent = 'Verifying bundle…';
  try {
    const response = await fetch('/api/datasets/open', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    });
    let body;
    try { body = await response.json(); } catch { throw new Error(`Local server returned an invalid response (${response.status}).`); }
    if (!response.ok) throw new Error(body.error || `Opening the prepared dataset failed (HTTP ${response.status}).`);
    state.catalog = body.catalog || await fetchJson('/api/datasets');
    populateCatalog(body.dataset_id);
    if (status) status.textContent = `Opened ${body.dataset_id}`;
    const dialog = $('open-dialog');
    if (dialog?.open) dialog.close();
    await loadDataset(body.dataset_id);
    return true;
  } catch (error) {
    if (status) status.textContent = error.message;
    showNotice('Could not open prepared dataset', `${error.message} No dataset was opened.`, true);
    return false;
  }
}

function refreshPlots() {
  state.plotQueue = state.plotQueue.then(async () => {
    if (!state.payload) return;
    await Promise.all([
      renderRadiusPlot($('radius-plot'), state.payload.analysis.members, state.colors, state.visibility, state.selectedId,
        (id, source, point) => selectTunnel(id, `${source} · point ${point.customdata[2]}`, true, { pointIndex: point.customdata[2] })),
      renderHeatmap($('similarity-plot'), state.payload.analysis, state.colors, state.selectedId, (id, result) => {
        $('pair-readout').textContent = pairDescription(result);
        selectTunnel(id, 'similarity heatmap');
      }),
    ]);
  }).catch(error => showNotice('Plot rendering error', error.message, true));
  return state.plotQueue;
}

async function selectTunnel(id, source = 'interface', updatePlots = true, details = null) {
  if (!state.payload?.analysis.members.some(member => member.tunnel_id === id)) return;
  state.selectedId = id;
  state.selectionSource = source;
  renderSelected(state);
  await state.viewer.select(id).catch(error => showNotice('3D selection error', error.message, true));
  await state.physicochemistry.selectTunnel(id);
  if (Number.isInteger(details?.pointIndex)) {
    const point = state.physicochemistry.scalar?.points.find(item => item.source_index === details.pointIndex);
    const layerId = point?.layer_id || point?.zero_length_layer_ids?.[0];
    if (layerId) await state.physicochemistry.selectLayer(layerId, '3D viewer point');
  }
  if (updatePlots) refreshPlots();
}

function applyVisibility(updatePlots = true) {
  if (!state.payload) return;
  const groups = { protein: $('show-proteins').checked, centerline: $('show-centerlines').checked, marker: $('show-bottlenecks').checked };
  state.viewer.setVisibility(state.visibility, groups);
  document.querySelectorAll('[data-visibility]').forEach(button => {
    const visible = state.visibility[button.dataset.visibility] !== false;
    button.classList.toggle('off', !visible);
    button.setAttribute('aria-pressed', String(visible));
    button.setAttribute('aria-label', `${visible ? 'Hide' : 'Show'} ${button.dataset.visibility}`);
  });
  const allVisible = Object.values(state.visibility).every(Boolean);
  $('toggle-all').textContent = allVisible ? 'Hide all' : 'Show all';
  if (updatePlots) refreshPlots();
}

function attachEvents() {
  $('load-dataset').addEventListener('click', () => loadDataset($('dataset-select').value));
  $('dataset-select').addEventListener('change', () => {
    const item = state.catalog.datasets.find(entry => entry.id === $('dataset-select').value);
    if (!item.available) showNotice('Dataset setup required', item.reason);
    else hideNotice();
  });
  $('dismiss-notice').addEventListener('click', hideNotice);
  $('tunnel-list').addEventListener('click', event => {
    const visibility = event.target.closest('[data-visibility]');
    const selection = event.target.closest('[data-select-tunnel]');
    if (visibility) {
      const id = visibility.dataset.visibility;
      state.visibility[id] = !state.visibility[id];
      applyVisibility();
    } else if (selection) selectTunnel(selection.dataset.selectTunnel, 'tunnel explorer');
  });
  $('toggle-all').addEventListener('click', () => {
    const makeVisible = !Object.values(state.visibility).every(Boolean);
    Object.keys(state.visibility).forEach(id => { state.visibility[id] = makeVisible; });
    applyVisibility();
  });
  ['show-proteins', 'show-centerlines', 'show-bottlenecks'].forEach(id => $(id).addEventListener('change', () => applyVisibility(false)));
  const onFilter = () => {
    state.filters.search = $('search-input').value;
    state.filters.association = $('filter-association').value;
    state.filters.qc = $('filter-qc').value;
    state.filters.structure = $('filter-structure').value;
    state.filters.labels = $('filter-labels').value;
    refreshFilteredViews();
  };
  let searchTimer = null;
  $('search-input').addEventListener('input', () => {
    clearTimeout(searchTimer);
    if (!$('search-input').value.trim()) {
      onFilter();
      return;
    }
    searchTimer = setTimeout(onFilter, 120);
  });
  ['filter-structure', 'filter-association', 'filter-qc', 'filter-labels'].forEach(id => $(id).addEventListener('change', onFilter));
  $('open-prepared').addEventListener('click', () => {
    const status = $('open-bundle-status');
    if (status) status.textContent = '';
    $('open-dialog').showModal();
    $('bundle-path').focus();
  });
  $('close-open-dialog').addEventListener('click', () => $('open-dialog').close());
  $('open-dialog').addEventListener('click', event => { if (event.target === $('open-dialog')) $('open-dialog').close(); });
  $('open-bundle-submit').addEventListener('click', () => openPreparedDataset($('bundle-path').value));
  $('bundle-path').addEventListener('keydown', event => {
    if (event.key === 'Enter') { event.preventDefault(); openPreparedDataset($('bundle-path').value); }
  });
  $('show-filtered').addEventListener('click', () => {
    filteredMembers(state).forEach(member => { state.visibility[member.tunnel_id] = true; });
    applyVisibility();
  });
  $('hide-filtered').addEventListener('click', () => {
    filteredMembers(state).forEach(member => { state.visibility[member.tunnel_id] = false; });
    applyVisibility();
  });
  $('apply-tolerance').addEventListener('click', async () => {
    const absoluteRaw = $('tol-absolute').value;
    const relativeRaw = $('tol-relative').value;
    const absolute = Number(absoluteRaw);
    const relative = Number(relativeRaw);
    if (absoluteRaw === '' || relativeRaw === '' || !Number.isFinite(absolute) || absolute < 0 || !Number.isFinite(relative) || relative < 0) {
      showNotice('Invalid comparison tolerance', 'Enter finite non-negative numbers for absolute tolerance (Å) and dimensionless relative tolerance.', true);
      return;
    }
    await loadDataset(state.payload.dataset.id, {
      tolerance: { absolute, relative },
      keepSelection: true,
      preserveFilters: true,
    });
  });
  $('open-qc').addEventListener('click', () => { if (state.payload) showDatasetQc(state.payload); });
  $('metrics-body').addEventListener('click', event => {
    const row = event.target.closest('[data-tunnel-row]');
    if (row) selectTunnel(row.dataset.tunnelRow, 'metrics table');
  });
  $('metrics-body').addEventListener('keydown', event => {
    const row = event.target.closest('[data-tunnel-row]');
    if (row && (event.key === 'Enter' || event.key === ' ')) { event.preventDefault(); selectTunnel(row.dataset.tunnelRow, 'metrics table'); }
  });
  document.querySelectorAll('[data-sort]').forEach(button => button.addEventListener('click', () => {
    const key = button.dataset.sort;
    state.sort.direction = state.sort.key === key ? -state.sort.direction : 1;
    state.sort.key = key;
    renderMetrics(state);
  }));
  $('reset-camera').addEventListener('click', () => state.viewer.resetCamera());
  $('focus-selected').addEventListener('click', () => {
    if (!state.visibility[state.selectedId]) showNotice('Selected tunnel is hidden', 'Enable its eye control in the tunnel explorer, then focus again.');
    else state.viewer.focus(state.selectedId);
  });
  $('open-provenance').addEventListener('click', () => {
    const member = state.payload.analysis.members.find(item => item.tunnel_id === state.selectedId);
    const structureId = state.structureAssociations[state.selectedId];
    const structure = state.payload.structures.find(item => item.structure_id === structureId);
    const annotation = (state.annotations || {})[state.selectedId] || {};
    showProvenance(member, state.payload.analysis, structure, annotation, state.bundle);
  });
  $('open-help').addEventListener('click', () => showHelp(state.catalog));
  $('close-dialog').addEventListener('click', closeDialog);
  $('info-dialog').addEventListener('click', event => { if (event.target === $('info-dialog')) closeDialog(); });
  let resizeTimer = null;
  window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      if (state.payload && !state.loading) refreshPlots();
    }, 180);
  });
}

async function initialize() {
  attachEvents();
  try {
    state.catalog = await fetchJson('/api/datasets');
    populateCatalog();
    await state.viewer.initialize();
    await loadDataset('synthetic');
  } catch (error) {
    setLoading(false);
    showNotice('Workbench initialization failed', `${error.message} Check the local terminal and vendored assets, then reload.`, true);
  }
}

window.tunnelomeApp = { state, loadDataset, openPreparedDataset, selectTunnel, refreshPlots, filteredMembers,
  physicochemistry: state.physicochemistry };
initialize();
