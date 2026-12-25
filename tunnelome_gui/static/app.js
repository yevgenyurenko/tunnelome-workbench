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
  loading: false, busyLabel: '', commitEpoch: 0, plotQueue: Promise.resolve(), viewer: null,
  lastOutcome: null, degraded: null, plotsUnavailable: false, lastPlotError: null,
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
  // Capture the committed dataset's metadata and cache at request time: a late response must be
  // validated against (and cached for) the dataset that issued it, never against a newer commit.
  const cache = state.structureCache;
  const metadata = state.structureById.get(structureId);
  if (!cache.has(key)) {
    const promise = fetchJson(`/api/datasets/${encodeURIComponent(datasetId)}/structures/${encodeURIComponent(structureId)}`)
      .then(structure => {
        if (!metadata || structure.sha256 !== metadata.sha256) {
          throw new Error(`Aligned structure hash mismatch for ${structureId}. Reload the dataset.`);
        }
        return structure;
      })
      .catch(error => {
        cache.delete(key);
        throw error;
      });
    cache.set(key, promise);
  }
  return cache.get(key);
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
    return `<a class="export-link" href="${escapeHtml(href)}" data-dataset-id="${escapeHtml(datasetId)}" data-absolute="${escapeHtml(String(state.tolerance.absolute))}" data-relative="${escapeHtml(String(state.tolerance.relative))}" download="${escapeHtml(name)}" title="${escapeHtml(name)} (byte-identical core export)">${escapeHtml(label)}</a>`;
  }).join('');
  $('open-qc').disabled = false;
}

function refreshFilteredViews() {
  if (!state.payload) return;
  renderTunnelList(state);
  renderMetrics(state);
}
function catalogOptionLabel(item) {
  // Clearly distinguish synthetic demonstrations, QC demonstrations, real scientific data and opened bundles.
  const category = item.kind === 'synthetic'
    ? ' · bundled synthetic benchmark'
    : item.kind === 'demo'
      ? ' · synthetic demonstration'
      : item.kind === 'qc_demo'
        ? ' · synthetic QC demo'
        : item.kind === 'genuine'
          ? (item.available ? ' · genuine local data' : ' — not loaded (not bundled)')
          : item.kind === 'prepared_bundle' ? ' · opened bundle' : '';
  return `${item.label}${category}`;
}
function populateCatalog(selectedId = 'synthetic') {
  const options = state.catalog.datasets.map(item => {
    const option = document.createElement('option');
    option.value = String(item.id);
    option.textContent = catalogOptionLabel(item);
    return option;
  });
  $('dataset-select').replaceChildren(...options);
  const ids = state.catalog.datasets.map(item => item.id);
  $('dataset-select').value = ids.includes(selectedId) ? selectedId : 'synthetic';
  const genuine = state.catalog.datasets.find(item => item.id === 'cyp3a4');
  const hint = $('genuine-setup-hint');
  if (hint) {
    if (genuine && !genuine.available) {
      $('genuine-setup-text').textContent = 'Genuine CYP3A4 data is not bundled. Select an authorized local dataset folder to enable it:';
      hint.hidden = false;
    } else {
      $('genuine-setup-text').textContent = '';
      hint.hidden = true;
    }
  }
}
function setLoading(loading) {
  state.loading = loading;
  $('workspace').setAttribute('aria-busy', String(loading));
  $('load-dataset').disabled = loading;
  $('dataset-select').disabled = loading;
  $('viewer-loading').hidden = !loading;
  refreshLoadButton();
}
function committedDatasetId() { return state.payload ? state.payload.dataset.id : null; }
function refreshLoadButton() {
  if (state.loading) { $('load-dataset').textContent = 'Loading…'; return; }
  const committed = committedDatasetId();
  const pending = committed !== null && $('dataset-select').value !== committed;
  $('load-dataset').textContent = pending ? 'Load selected dataset' : 'Reload dataset';
}
// The selector must never name a dataset other than the committed one unless the person has picked
// a new entry and not yet pressed "Load": every programmatic path restores it to the committed id.
function syncSelectorToCommitted() {
  const committed = committedDatasetId();
  const select = $('dataset-select');
  if (committed !== null && [...select.options].some(option => option.value === committed)) select.value = committed;
  refreshLoadButton();
}
// Concurrency policy: operations are serialized and a request that arrives while another is running
// is rejected visibly. It never changes the displayed dataset identity, selector or tolerances.
function acquireBusy(label) {
  if (state.loading) return false;
  state.busyLabel = label;
  setLoading(true);
  hideNotice();
  return true;
}
function releaseBusy() {
  state.busyLabel = '';
  setLoading(false);
  syncSelectorToCommitted();
}
function rejectConcurrent(request) {
  showNotice('Another operation is in progress',
    `Cannot ${request} while "${state.busyLabel}" is running. Wait for it to finish and retry. The displayed dataset was not changed.`, true);
  syncSelectorToCommitted();
  if (state.payload) syncToleranceInputs();
  return false;
}

// ---- 14A-V: explicit degraded state -------------------------------------------------------------
// After the commit point the dataset identity (selector, tables, provenance, exports) is already the
// new one. If a later stage fails, every view that did not finish is cleared and labelled unavailable
// so that nothing from the previous dataset (or a half-built scene) is presented as belonging to it.
const VIEW_STAGES = ['3D scene', 'plots', 'physicochemistry panel'];
function viewsFrom(stage) {
  const index = VIEW_STAGES.indexOf(stage);
  return index >= 0 ? VIEW_STAGES.slice(index) : VIEW_STAGES.slice(); // 'commit' stage: nothing is trustworthy
}
function invalidatePlots(message) {
  state.plotsUnavailable = true;
  for (const id of ['radius-plot', 'similarity-plot']) {
    const element = $(id);
    try { if (element.data && window.Plotly) window.Plotly.purge(element); } catch { /* element is cleared below anyway */ }
    element.innerHTML = `<p class="muted view-unavailable" role="status">${escapeHtml(message)}</p>`;
  }
  $('pair-readout').textContent = 'Plots unavailable for this dataset view. Use Reload dataset.';
}
async function invalidateViews(stage, reason) {
  const dataset = committedDatasetId();
  const cleared = viewsFrom(stage);
  if (cleared.includes('3D scene')) {
    try { await state.viewer.invalidate(); } catch { /* scene is hidden below regardless */ }
    $('viewer-unavailable-reason').textContent = `${reason} Dataset "${dataset}" is active but its 3D scene is not available. Use Reload dataset.`;
    $('viewer-unavailable').hidden = false;
  }
  if (cleared.includes('plots')) invalidatePlots(`Plots for "${dataset}" are unavailable: ${reason} Use Reload dataset.`);
  if (cleared.includes('physicochemistry panel')) {
    state.physicochemistry.markUnavailable(`Physicochemistry for "${dataset}" is unavailable: ${reason}`);
  }
  state.degraded = { datasetId: dataset, stage, cleared };
  $('workspace').setAttribute('data-degraded-stage', stage);
  return cleared;
}
function clearDegraded() {
  state.degraded = null;
  $('workspace').removeAttribute('data-degraded-stage');
  $('viewer-unavailable').hidden = true;
}

async function loadDataset(id, options = {}) {
  const label = options.tolerance ? `applying comparison tolerance to ${id}` : `loading dataset ${id}`;
  if (!acquireBusy(label)) return rejectConcurrent(options.tolerance ? 'apply the tolerance' : `load dataset "${id}"`);
  try {
    return await commitDataset(id, options);
  } finally {
    releaseBusy();
  }
}

// Fetches first (no shared state touched), derives every value, then commits synchronously so the
// payload, selector, tables, exports and provenance change together. Callers hold the busy lock.
async function commitDataset(id, options = {}) {
  let committed = false;
  let stage = 'request';
  const previousId = committedDatasetId();
  state.lastOutcome = { requested: id, committed: false, stage, error: null, previousId };
  try {
    const requestedTolerance = options.tolerance || null;
    const payload = await fetchJson(datasetUrl(id, requestedTolerance));
    stage = 'validation';
    if (payload?.dataset?.id !== id) throw new Error(`The server answered with dataset "${payload?.dataset?.id}" for request "${id}".`);
    if (!payload.analysis?.members?.length) throw new Error('The dataset contains no tunnels.');
    const members = payload.analysis.members;
    const previousSelected = options.keepSelection && committedDatasetId() === id ? state.selectedId : null;
    const filters = options.preserveFilters
      ? state.filters : { search: '', association: 'all', qc: 'all', structure: 'all', labels: 'all' };
    const colors = Object.fromEntries(members.map((member, index) => [member.tunnel_id, TUNNEL_COLORS[index % TUNNEL_COLORS.length]]));
    const visibility = Object.fromEntries(members.map(member => [member.tunnel_id, true]));
    const selectedId = previousSelected && members.some(member => member.tunnel_id === previousSelected)
      ? previousSelected : members[0].tunnel_id;
    const tolerance = {
      absolute: payload.analysis.analysis_configuration.absolute_tolerance_angstrom,
      relative: payload.analysis.analysis_configuration.relative_tolerance,
    };
    // ---- commit point: everything below runs synchronously up to the first await ----
    stage = 'commit';
    committed = true;
    state.lastOutcome = { requested: id, committed: true, stage, error: null, previousId };
    clearDegraded();
    state.commitEpoch += 1;
    state.payload = payload;
    state.annotations = payload.member_annotations || {};
    state.bundle = payload.bundle || null;
    state.structureById = new Map((payload.structures || []).map(structure => [structure.structure_id, structure]));
    state.structureAssociations = payload.structure_associations || {};
    state.structureCache = new Map();
    state.filters = filters;
    state.colors = colors;
    state.visibility = visibility;
    state.physicochemistry.reset(payload, options.keepSelection);
    state.selectedId = selectedId;
    state.selectionSource = options.keepSelection ? state.selectionSource : 'dataset';
    state.sort = { key: 'pdb_id', direction: 1 };
    state.tolerance = tolerance;
    $('dataset-select').value = payload.dataset.id;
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
    stage = '3D scene';
    state.lastOutcome.stage = stage;
    await state.viewer.load(payload, state.colors, {
      getStructure: fetchStructure,
      selectedId: state.selectedId,
      onStructureLoaded: () => applyVisibility(false),
      onStructureError: error => showNotice('3D structure loading error', error.message, true),
    });
    applyVisibility(false);
    await state.viewer.select(state.selectedId);
    stage = 'plots';
    state.lastOutcome.stage = stage;
    if (!(await refreshPlots())) throw state.lastPlotError || new Error('Plot rendering failed.');
    stage = 'physicochemistry panel';
    state.lastOutcome.stage = stage;
    await state.physicochemistry.selectTunnel(state.selectedId);
    if (state.physicochemistry.lastError) throw state.physicochemistry.lastError;
    $('pair-readout').textContent = 'Select a cell to inspect a pair.';
    return true;
  } catch (error) {
    state.lastOutcome = { ...state.lastOutcome, committed, stage, error: error.message };
    if (!committed) {
      // Nothing was changed: the previously committed dataset (if any) remains fully active.
      const active = state.payload ? ` The previously displayed dataset "${state.payload.dataset.id}" is unchanged.` : '';
      showNotice('Could not load dataset', `${error.message} No partial dataset was substituted.${active}`, true);
      if (!state.payload) $('dataset-title').textContent = 'Dataset unavailable';
      // A rejected tolerance request must not leave the rejected numbers in the inputs while the
      // active (unchanged) tolerance is what the tables, plots and exports reflect.
      if (state.payload) syncToleranceInputs();
    } else {
      // The new dataset is committed (selector, tables, exports and provenance agree); only a later
      // stage failed. Clear every view that did not finish and say exactly what is and is not usable.
      const cleared = await invalidateViews(stage, `${stage} did not finish: ${error.message}`);
      showNotice('Dataset loaded with errors',
        `"${state.payload.dataset.id}" is now the active dataset (selector, tables, provenance and exports refer to it), but its ${stage} did not finish: ${error.message} Cleared as unavailable: ${cleared.join(', ')}. Use Reload dataset before relying on those views.`, true);
    }
    return false;
  }
}

async function openPreparedDataset(path) {
  const status = $('open-bundle-status');
  if (!acquireBusy('opening a prepared dataset')) {
    if (status) status.textContent = 'Another dataset operation is in progress. Wait for it to finish, then retry.';
    return rejectConcurrent('open a prepared dataset');
  }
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
    // Refresh the catalog but keep the selector on the committed dataset until the new one commits.
    populateCatalog(committedDatasetId() || 'synthetic');
    if (status) status.textContent = `Loading ${body.dataset_id}…`;
    const opened = await commitDataset(body.dataset_id);
    if (opened) {
      if (status) status.textContent = `Opened ${body.dataset_id}`;
      const dialog = $('open-dialog');
      if (dialog?.open) dialog.close();
    } else if (status) {
      const outcome = state.lastOutcome || {};
      if (outcome.committed) {
        // 14A-V: the new dataset IS active; only part of its display failed.
        status.textContent = `Opened ${body.dataset_id}, but its ${outcome.stage} did not finish. "${body.dataset_id}" is now the active dataset; the incomplete views were cleared. Use Reload dataset.`;
      } else if (outcome.previousId) {
        status.textContent = `Verified ${body.dataset_id}, but it could not be displayed. The previously displayed dataset "${outcome.previousId}" is unchanged.`;
      } else {
        status.textContent = `Verified ${body.dataset_id}, but it could not be displayed. No dataset is currently displayed.`;
      }
    }
    return opened;
  } catch (error) {
    if (status) status.textContent = error.message;
    showNotice('Could not open prepared dataset', `${error.message} No dataset was opened.`, true);
    return false;
  } finally {
    releaseBusy();
  }
}

// ---- Task 14A-P-UX: user-mediated native folder chooser -------------------------------------
// The browser cannot read arbitrary local paths. The loopback server opens the operating
// system's folder chooser for the desktop user; the request carries only a dialog purpose and
// cancelling returns null. Typing or pasting a path stays available as the advanced option.
async function browseFolder(purpose, inputId, statusElement) {
  const button = purpose === 'genuine' ? $('browse-genuine') : $('browse-bundle');
  if (statusElement) statusElement.textContent = 'Opening the folder chooser on this computer…';
  if (button) button.disabled = true;
  try {
    const response = await fetch('/api/select-folder', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ purpose }),
    });
    let body;
    try { body = await response.json(); } catch { throw new Error(`Local server returned an invalid response (${response.status}).`); }
    if (!response.ok) throw new Error(body.error || `Folder selection failed (HTTP ${response.status}).`);
    if (body.status === 'cancelled') {
      if (statusElement) statusElement.textContent = 'Folder selection cancelled. Nothing changed.';
      return null;
    }
    if (body.status !== 'selected' || typeof body.path !== 'string') throw new Error('The local server did not return a folder selection.');
    $(inputId).value = body.path;
    if (statusElement) statusElement.textContent = 'Folder selected. Use the button below to validate and load it.';
    return body.path;
  } catch (error) {
    if (statusElement) statusElement.textContent = error.message;
    showNotice('Folder chooser unavailable', `${error.message} You can still type or paste the folder path in the field.`, true);
    return null;
  } finally {
    if (button) button.disabled = false;
  }
}

// ---- Task 14A-P-UX: genuine CYP3A4 dataset without command-line parameters ------------------
async function configureGenuineDataset(path) {
  const status = $('genuine-status');
  if (!acquireBusy('configuring the genuine CYP3A4 dataset')) return rejectConcurrent('configure the genuine CYP3A4 dataset');
  if (status) status.textContent = 'Checking the selected genuine dataset folder…';
  try {
    const response = await fetch('/api/genuine/configure', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    });
    let body;
    try { body = await response.json(); } catch { throw new Error(`Local server returned an invalid response (${response.status}).`); }
    if (!response.ok) throw new Error(body.error || `Configuring the genuine dataset failed (HTTP ${response.status}).`);
    state.catalog = body.catalog || await fetchJson('/api/datasets');
    populateCatalog(committedDatasetId() || 'synthetic');
    if (status) status.textContent = 'Validating and loading the genuine CYP3A4 dataset…';
    const loaded = await commitDataset('cyp3a4');
    if (loaded) {
      if (status) status.textContent = 'Genuine CYP3A4 dataset loaded.';
      const dialog = $('genuine-dialog');
      if (dialog?.open) dialog.close();
    } else if (status) {
      const outcome = state.lastOutcome || {};
      status.textContent = outcome.committed
        ? `Configured, but its ${outcome.stage} did not finish. Use Reload dataset.`
        : `The genuine dataset could not be loaded. ${outcome.previousId ? `The previously displayed dataset "${outcome.previousId}" is unchanged.` : 'No dataset is currently displayed.'}`;
    }
    return loaded;
  } catch (error) {
    if (status) status.textContent = error.message;
    showNotice('Could not configure genuine dataset', `${error.message} The current dataset is unchanged.`, true);
    return false;
  } finally {
    releaseBusy();
  }
}

// ---- Task 14A-P-UX: accessible expand/restore control for the scientific plot panels --------
function setPlotMaximized(panelId, maximize) {
  const panel = $(panelId);
  if (!panel) return;
  const active = panel.classList.contains('plot-maximized');
  if (maximize === active) return;
  document.querySelectorAll('.panel.plot-maximized').forEach(other => {
    if (other !== panel) {
      other.classList.remove('plot-maximized');
      other.querySelectorAll('.plot-expand').forEach(button => {
        button.setAttribute('aria-pressed', 'false');
        button.title = button.dataset.expandTarget === 'heatmap-panel' ? 'Expand centerline distance heatmap' : 'Expand radius plot';
        button.textContent = '⤢';
      });
    }
  });
  panel.classList.toggle('plot-maximized', maximize);
  document.body.classList.toggle('plot-maximized-open', maximize);
  panel.querySelectorAll('.plot-expand').forEach(button => {
    button.setAttribute('aria-pressed', String(maximize));
    button.title = maximize ? 'Restore plot' : (panelId === 'heatmap-panel' ? 'Expand centerline distance heatmap' : 'Expand radius plot');
    button.textContent = maximize ? '✕' : '⤢';
  });
  if (state.payload) refreshPlots();
}
function restoreAllPlots() {
  document.querySelectorAll('.panel.plot-maximized').forEach(panel => setPlotMaximized(panel.id, false));
}

function refreshPlots() {
  state.plotQueue = state.plotQueue.then(async () => {
    if (!state.payload) return true;
    if (state.plotsUnavailable) {
      for (const id of ['radius-plot', 'similarity-plot']) $(id).innerHTML = '';
    }
    state.lastPlotError = null;
    await Promise.all([
      renderRadiusPlot($('radius-plot'), state.payload.analysis.members, state.colors, state.visibility, state.selectedId,
        (id, source, point) => selectTunnel(id, `${source} · point ${point.customdata[2]}`, true, { pointIndex: point.customdata[2] })),
      renderHeatmap($('similarity-plot'), state.payload.analysis, state.colors, state.selectedId, (id, result) => {
        $('pair-readout').textContent = pairDescription(result);
        selectTunnel(id, 'similarity heatmap');
      }),
    ]);
    state.plotsUnavailable = false;
    return true;
  }).catch(error => {
    // Never leave the previous dataset's (or a half-updated) chart on screen as if it were current.
    state.lastPlotError = error;
    const dataset = committedDatasetId();
    invalidatePlots(`Plot rendering failed${dataset ? ` for "${dataset}"` : ''}: ${error.message}`);
    showNotice('Plot rendering error', `${error.message} The plots were cleared instead of showing outdated content. Use Reload dataset.`, true);
    return false;
  });
  return state.plotQueue;
}

async function selectTunnel(id, source = 'interface', updatePlots = true, details = null) {
  if (!state.payload?.analysis.members.some(member => member.tunnel_id === id)) return;
  const epoch = state.commitEpoch;
  state.selectedId = id;
  state.selectionSource = source;
  renderSelected(state);
  await state.viewer.select(id).catch(error => showNotice('3D selection error', error.message, true));
  if (epoch !== state.commitEpoch) return; // a newer dataset was committed while awaiting
  await state.physicochemistry.selectTunnel(id);
  if (epoch !== state.commitEpoch) return;
  if (Number.isInteger(details?.pointIndex)) {
    const point = state.physicochemistry.scalar?.points.find(item => item.source_index === details.pointIndex);
    const layerId = point?.layer_id || point?.zero_length_layer_ids?.[0];
    if (layerId) await state.physicochemistry.selectLayer(layerId, '3D viewer point');
  }
  if (updatePlots && epoch === state.commitEpoch) refreshPlots();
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
    refreshLoadButton();
  });
  // Exports must never silently refer to a dataset other than the one on screen.
  for (const containerId of ['export-links', 'pc-export-links']) {
    $(containerId).addEventListener('click', event => {
      const link = event.target.closest('a[data-dataset-id]');
      if (!link) return;
      const stale = state.loading || !state.payload || link.dataset.datasetId !== state.payload.dataset.id
        || (link.dataset.absolute !== undefined && (Number(link.dataset.absolute) !== state.tolerance.absolute
          || Number(link.dataset.relative) !== state.tolerance.relative));
      if (stale) {
        event.preventDefault();
        showNotice('Export blocked', 'This export does not match the dataset currently displayed, or a dataset operation is still running. Wait for loading to finish and retry.', true);
      }
    });
  }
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
  $('browse-bundle').addEventListener('click', () => browseFolder('bundle', 'bundle-path', $('open-bundle-status')));
  $('configure-genuine').addEventListener('click', () => {
    if ($('genuine-status')) $('genuine-status').textContent = '';
    $('genuine-dialog').showModal();
    $('genuine-path').focus();
  });
  $('close-genuine-dialog').addEventListener('click', () => $('genuine-dialog').close());
  $('genuine-dialog').addEventListener('click', event => { if (event.target === $('genuine-dialog')) $('genuine-dialog').close(); });
  $('browse-genuine').addEventListener('click', () => browseFolder('genuine', 'genuine-path', $('genuine-status')));
  $('configure-genuine-submit').addEventListener('click', () => configureGenuineDataset($('genuine-path').value));
  $('genuine-path').addEventListener('keydown', event => {
    if (event.key === 'Enter') { event.preventDefault(); configureGenuineDataset($('genuine-path').value); }
  });
  document.querySelectorAll('.plot-expand').forEach(button => button.addEventListener('click', () => {
    const panel = $(button.dataset.expandTarget);
    if (panel) setPlotMaximized(panel.id, !panel.classList.contains('plot-maximized'));
  }));
  document.addEventListener('keydown', event => { if (event.key === 'Escape') restoreAllPlots(); });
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
    if (!state.payload) {
      showNotice('No dataset loaded', 'Load a dataset before applying a comparison tolerance.', true);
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
    const health = await fetchJson('/api/health');
    const versionBadge = $('app-version');
    if (versionBadge && health?.app_version) versionBadge.textContent = `v${health.release_version || health.app_version}`;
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
  browseFolder, configureGenuineDataset, setPlotMaximized, restoreAllPlots,
  physicochemistry: state.physicochemistry };
initialize();
