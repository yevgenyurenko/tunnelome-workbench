import { TUNNEL_COLORS } from './geometry.js';
import { MolecularViewport } from './viewer.js';
import { pairDescription, renderHeatmap, renderRadiusPlot } from './plots.js';
import { renderMetrics, renderSelected, renderSummary, renderTunnelList } from './ui.js';
import { closeDialog, showHelp, showProvenance } from './provenance.js';

const $ = id => document.getElementById(id);
const state = {
  catalog: null, payload: null, selectedId: null, selectionSource: null,
  visibility: {}, colors: {}, sort: { key: 'pdb_id', direction: 1 },
  loading: false, plotQueue: Promise.resolve(), viewer: null,
};
state.viewer = new MolecularViewport($('molstar-viewport'), (id, source) => selectTunnel(id, source));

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
function populateCatalog() {
  $('dataset-select').innerHTML = state.catalog.datasets.map(item => `<option value="${item.id}">${item.label}${item.available ? '' : ' — setup required'}</option>`).join('');
  $('dataset-select').value = 'synthetic';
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

async function loadDataset(id) {
  if (state.loading) return;
  setLoading(true);
  hideNotice();
  try {
    const payload = await fetchJson(`/api/datasets/${id}`);
    state.payload = payload;
    state.colors = Object.fromEntries(payload.analysis.members.map((member, index) => [member.tunnel_id, TUNNEL_COLORS[index % TUNNEL_COLORS.length]]));
    state.visibility = Object.fromEntries(payload.analysis.members.map(member => [member.tunnel_id, true]));
    state.selectedId = payload.analysis.members[0].tunnel_id;
    state.selectionSource = 'dataset';
    state.sort = { key: 'pdb_id', direction: 1 };
    renderSummary(payload);
    renderTunnelList(state);
    renderMetrics(state);
    renderSelected(state);
    await state.viewer.load(payload, state.colors);
    applyVisibility(false);
    await state.viewer.select(state.selectedId);
    await refreshPlots();
    $('pair-readout').textContent = 'Select a cell to inspect a pair.';
  } catch (error) {
    showNotice('Could not load dataset', `${error.message} No partial dataset was substituted.`, true);
    if (!state.payload) $('dataset-title').textContent = 'Dataset unavailable';
  } finally {
    setLoading(false);
  }
}

function refreshPlots() {
  state.plotQueue = state.plotQueue.then(async () => {
    if (!state.payload) return;
    await Promise.all([
      renderRadiusPlot($('radius-plot'), state.payload.analysis.members, state.colors, state.visibility, state.selectedId,
        (id, source, point) => selectTunnel(id, `${source} · point ${point.customdata[2]}`)),
      renderHeatmap($('similarity-plot'), state.payload.analysis, state.colors, state.selectedId, (id, result) => {
        $('pair-readout').textContent = pairDescription(result);
        selectTunnel(id, 'similarity heatmap');
      }),
    ]);
  }).catch(error => showNotice('Plot rendering error', error.message, true));
  return state.plotQueue;
}

function selectTunnel(id, source = 'interface', updatePlots = true) {
  if (!state.payload?.analysis.members.some(member => member.tunnel_id === id)) return;
  state.selectedId = id;
  state.selectionSource = source;
  renderSelected(state);
  state.viewer.select(id).catch(error => showNotice('3D selection error', error.message, true));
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
    const structure = state.payload.structures.find(item => item.tunnel_id === state.selectedId);
    showProvenance(member, state.payload.analysis, structure);
  });
  $('open-help').addEventListener('click', () => showHelp(state.catalog));
  $('close-dialog').addEventListener('click', closeDialog);
  $('info-dialog').addEventListener('click', event => { if (event.target === $('info-dialog')) closeDialog(); });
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

window.tunnelomeApp = { state, loadDataset, selectTunnel, refreshPlots };
initialize();
