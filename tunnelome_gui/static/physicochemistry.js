import { escapeHtml, shortName } from './geometry.js';
import { PC_MISSING_COLOR, propertyColor, propertyDomain, renderLayerPropertyPlot } from './plots.js';
import { renderMetrics, renderSelected, renderTunnelList } from './ui.js';
import { showPhysicochemistryProvenance, showScalarProvenance } from './provenance.js';

const $ = id => document.getElementById(id);
const missingText = value => value.missing_reason ? `Unavailable · ${value.missing_reason}` : 'Available';

class BoundedClientCache {
  constructor(limit = 96) { this.limit = limit; this.values = new Map(); this.hits = 0; this.misses = 0; }
  get(key) {
    if (!this.values.has(key)) { this.misses += 1; return null; }
    const value = this.values.get(key);
    this.values.delete(key); this.values.set(key, value); this.hits += 1;
    return value;
  }
  set(key, value) {
    this.values.delete(key); this.values.set(key, value);
    while (this.values.size > this.limit) this.values.delete(this.values.keys().next().value);
    return value;
  }
  delete(key) { this.values.delete(key); }
  clear() { this.values.clear(); }
}

export class PhysicochemistryWorkspace {
  constructor(state, fetchJson, notify) {
    this.state = state;
    this.fetchJson = fetchJson;
    this.notify = notify;
    this.cache = new BoundedClientCache(96);
    this.summaryCache = new BoundedClientCache(128);
    this.property = 'Hydropathy';
    this.colorNamespace = 'palette';
    this.paletteColors = {};
    this.summary = null;
    this.layers = null;
    this.scalar = null;
    this.selectedLayerId = null;
    this.layerGeneration = 0;
    this.generation = 0;
    this.lastError = null;
    this.colorGeneration = 0;
    this.appearanceQueue = Promise.resolve();
    this.appliedColorMode = null;
    this.start = 0;
    this.limit = 2000;
    this.metrics = { api: [], interactions: [], cache: [this.cache, this.summaryCache] };
    this.attach();
  }

  get descriptor() { return this.state.payload?.physicochemistry || { available: false, members: {} }; }
  get available() { return Boolean(this.descriptor.available && this.state.selectedId); }

  cached(cache, key, url) {
    let promise = cache.get(key);
    if (promise) return promise;
    promise = this.fetchJson(url).then(value => {
      const elapsed = performance.now() - started;
      this.metrics.api.push({ url, milliseconds: elapsed, status: 'pass' });
      if (this.metrics.api.length > 200) this.metrics.api.shift();
      return value;
    }).catch(error => {
      cache.delete(key);
      this.metrics.api.push({ url, status: 'error', message: error.message });
      throw error;
    });
    const started = performance.now();
    cache.set(key, promise);
    return promise;
  }

  reset(payload, preserve = false) {
    // Selection identity may be preserved by the app; scientific values never are.
    void preserve;
    this.generation += 1;
    this.colorGeneration += 1;
    this.appliedColorMode = null;
    this.paletteColors = { ...this.state.colors };
    this.clearSelectionData();
    const available = Boolean(payload.physicochemistry?.available);
    $('pc-empty').hidden = available;
    $('pc-content').hidden = !available;
    $('pc-workspace').classList.toggle('unavailable', !available);
    $('pc-member-title').textContent = 'No source selection';
    this.clearRendering(available
      ? 'Select a tunnel to load original physicochemistry.'
      : 'No physicochemical extension is declared for this dataset. Geometry remains available.');
    if (available) {
      const registry = payload.physicochemistry.property_registry;
      $('pc-property').innerHTML = registry.map(item => `<option value="${escapeHtml(item.name)}">${escapeHtml(item.name)} — ${escapeHtml(item.label)}</option>`).join('');
      if (!registry.some(item => item.name === this.property)) this.property = registry[0].name;
      $('pc-property').value = this.property;
      $('pc-color-namespace').value = this.colorNamespace;
      $('pc-color-legend').textContent = 'Categorical tunnel palette · geometry identity only';
      this.populateExports();
    } else {
      this.colorNamespace = 'palette';
      $('pc-color-namespace').value = 'palette';
      $('pc-export-links').innerHTML = '';
      $('pc-color-legend').textContent = 'Categorical tunnel palette · geometry identity only';
    }
  }

  clearSelectionData() {
    this.layerGeneration += 1;
    this.summary = null; this.layers = null; this.scalar = null;
    this.selectedLayerId = null; this.start = 0;
    $('pc-open-provenance').disabled = true;
    $('pc-raw-charge').disabled = true;
    $('pc-page-prev').disabled = true;
    $('pc-page-next').disabled = true;
  }

  clearRendering(message) {
    $('pc-summary-namespaces').innerHTML = `<p class="muted" role="status">${escapeHtml(message)}</p>`;
    $('pc-layer-body').innerHTML = '';
    $('pc-layer-detail').innerHTML = `<p class="muted">${escapeHtml(message)}</p>`;
    $('pc-charge-note').textContent = message;
    $('pc-range-label').textContent = message;
    if ($('pc-layer-plot').data) window.Plotly.purge($('pc-layer-plot'));
  }

  // 14A-V: explicit "could not be shown" state used when the surrounding dataset load failed after commit.
  markUnavailable(message) {
    this.generation += 1;
    this.colorGeneration += 1;
    this.appliedColorMode = null;
    this.clearSelectionData();
    $('pc-member-title').textContent = 'Physicochemistry unavailable';
    this.clearRendering(`${message} Values are unavailable, not zero.`);
    $('pc-workspace').setAttribute('aria-busy', 'false');
  }

  renderUnavailable(memberId, reason) {
    const member = this.state.payload?.analysis.members.find(item => item.tunnel_id === memberId);
    $('pc-member-title').textContent = `${member ? shortName(member) : memberId || 'No source selection'} · physicochemistry unavailable`;
    this.clearRendering(`${reason} Values are unavailable, not zero.`);
  }

  renderLoading(memberId) {
    const member = this.state.payload?.analysis.members.find(item => item.tunnel_id === memberId);
    $('pc-member-title').textContent = `${member ? shortName(member) : memberId} · loading physicochemistry…`;
    this.clearRendering('Loading the selected tunnel; previous values have been cleared.');
  }

  currentSelection(generation, memberId, datasetId, contentKey) {
    return generation === this.generation && this.state.selectedId === memberId
      && this.state.payload?.dataset.id === datasetId && this.descriptor.content_key === contentKey;
  }

  async selectTunnel(memberId) {
    // Invalidate both selection and colouring before every possible early return.
    const generation = ++this.generation;
    this.lastError = null;
    this.colorGeneration += 1;
    this.appliedColorMode = null;
    const requestedStart = this.start;
    this.clearSelectionData();
    const interactionStarted = performance.now();
    const contentKey = this.descriptor.content_key;
    const datasetId = this.state.payload?.dataset.id;
    $('pc-workspace').setAttribute('aria-busy', 'true');
    if (!this.available || !this.descriptor.members[memberId]) {
      const reason = this.descriptor.available
        ? 'No physicochemistry record exists for this tunnel.'
        : 'No physicochemical extension is declared for this dataset.';
      this.renderUnavailable(memberId, reason);
      try {
        await this.state.viewer.selectLayer(memberId, [], null);
        if (!this.currentSelection(generation, memberId, datasetId, contentKey)) return;
        await this.applyTunnelColors();
      } catch (error) {
        if (this.currentSelection(generation, memberId, datasetId, contentKey)) {
          this.lastError = error;
          this.notify('Physicochemistry unavailable-state error', error.message, true);
        }
      } finally {
        if (this.currentSelection(generation, memberId, datasetId, contentKey)) {
          $('pc-workspace').setAttribute('aria-busy', 'false');
        }
      }
      return;
    }
    this.start = requestedStart;
    this.renderLoading(memberId);
    const member = encodeURIComponent(memberId);
    const root = `/api/datasets/${encodeURIComponent(datasetId)}/physicochemistry/${member}`;
    try {
      const [summary, layers, scalar] = await Promise.all([
        this.cached(this.summaryCache, `${contentKey}:${memberId}:summary`, `${root}/summary`),
        this.cached(this.cache, `${contentKey}:${memberId}:${this.property}:${this.start}`, `${root}/layers?property=${encodeURIComponent(this.property)}&start=${this.start}&limit=${this.limit}`),
        this.cached(this.cache, `${contentKey}:${memberId}:analytical`, `${root}/scalar-fields/mole:Charge?view=analytical&start=0&limit=10000`),
      ]);
      if (!this.currentSelection(generation, memberId, datasetId, contentKey)) return;
      this.summary = summary; this.layers = layers; this.scalar = scalar;
      if (!layers.layers.some(layer => layer.layer_id === this.selectedLayerId)) {
        this.selectedLayerId = layers.layers[0]?.layer_id || null;
      }
      this.renderSummary();
      this.renderLayers();
      await this.renderPlot();
      if (!this.currentSelection(generation, memberId, datasetId, contentKey)) return;
      const selectedLayer = layers.layers.find(layer => layer.layer_id === this.selectedLayerId);
      if (selectedLayer) await this.state.viewer.selectLayer(memberId,
        selectedLayer.point_indices.length ? selectedLayer.point_indices : selectedLayer.marker_point_indices,
        selectedLayer.layer_id);
      if (!this.currentSelection(generation, memberId, datasetId, contentKey)) return;
      await this.applyTunnelColors();
      if (!this.currentSelection(generation, memberId, datasetId, contentKey)) return;
      this.metrics.interactions.push({ kind: 'tunnel_selection', memberId, milliseconds: performance.now() - interactionStarted });
    } catch (error) {
      if (this.currentSelection(generation, memberId, datasetId, contentKey)) {
        this.lastError = error;
        // Do not leave the "loading…" placeholder (or half-rendered content) as if it were a result.
        this.clearSelectionData();
        this.renderUnavailable(memberId, `Physicochemistry could not be loaded: ${error.message}`);
        this.notify('Physicochemistry loading error', error.message, true);
      }
    } finally {
      if (this.currentSelection(generation, memberId, datasetId, contentKey)) {
        $('pc-workspace').setAttribute('aria-busy', 'false');
      }
    }
  }

  renderSummary() {
    if (!this.summary) return;
    $('pc-open-provenance').disabled = false;
    $('pc-raw-charge').disabled = false;
    const registry = new Map(this.summary.property_registry.map(item => [item.name, item]));
    $('pc-member-title').textContent = shortName(this.state.payload.analysis.members.find(item => item.tunnel_id === this.state.selectedId));
    $('pc-summary-namespaces').innerHTML = Object.entries(this.summary.namespaces).map(([namespace, block]) => `
      <section class="pc-namespace" data-pc-namespace="${namespace}">
        <h3>${escapeHtml(block.label)}</h3><p>${escapeHtml(block.description)}</p>
        <div class="pc-value-table" role="table" aria-label="${escapeHtml(block.label)}">
          ${[...registry.values()].map(property => {
            const value = block.properties[property.name];
            const missing = value.raw === null;
            return `<div class="pc-value-row ${missing ? 'missing' : ''}" role="row" title="${escapeHtml(property.label)} · ${escapeHtml(property.unit)}">
              <span role="cell">${escapeHtml(property.name)}</span>
              <strong role="cell">${escapeHtml(value.raw ?? '—')}</strong>
              <small role="cell">${value.source_precision ? `${value.source_precision.decimal_places} dp` : 'precision —'}</small>
              <em role="cell" title="${escapeHtml(property.unit)}">${escapeHtml(missingText(value))}</em>
            </div>`;
          }).join('')}
        </div>
      </section>`).join('');
    const charge = this.summary.scalar_fields[0];
    $('pc-charge-note').textContent = `Point Charge: analytical values null · ${charge.analytical_series.missing_reason} · display disabled. Valid summary/layer Charge above is not masked.`;
  }

  renderLayers() {
    if (!this.layers) return;
    $('pc-layer-body').innerHTML = this.layers.layers.map(layer => {
      const selected = layer.layer_id === this.selectedLayerId;
      const flags = [layer.flags.LocalMinimum.effective_value ? 'Local min' : '',
        layer.flags.Bottleneck.effective_value ? 'MOLE bottleneck' : '', layer.zero_length ? 'zero length' : ''].filter(Boolean).join(' · ') || '—';
      return `<tr data-pc-layer="${escapeHtml(layer.layer_id)}" class="${selected ? 'selected' : ''}" aria-selected="${selected}" tabindex="0">
        <td>${layer.source_index}</td><td class="numeric">${escapeHtml(layer.geometry.StartDistance.raw)}</td>
        <td class="numeric">${escapeHtml(layer.geometry.EndDistance.raw)}</td>
        <td class="numeric ${layer.value.raw === null ? 'pc-missing-text' : ''}">${escapeHtml(layer.value.raw ?? `— ${layer.value.missing_reason}`)}</td>
        <td>${escapeHtml(flags)}</td><td>${layer.residues.length}</td><td>${layer.point_indices.length}</td>
      </tr>`;
    }).join('');
    $('pc-range-label').textContent = `${this.layers.start + 1}–${this.layers.start + this.layers.layers.length} of ${this.layers.total} layers · ${this.layers.mapping_counts.unmapped_tail || 0} tail points`;
    $('pc-page-prev').disabled = this.layers.start === 0;
    $('pc-page-next').disabled = !this.layers.has_more;
    this.renderLayerDetail();
  }

  renderLayerDetail() {
    const layer = this.layers?.layers.find(item => item.layer_id === this.selectedLayerId);
    if (!layer) {
      $('pc-layer-detail').innerHTML = '<p class="muted">Select a layer row or plot point.</p>';
      return;
    }
    const value = layer.value;
    const residues = layer.residues.map((residue, index) => `<li><code>${escapeHtml(residue.raw)}</code><span>chain ${escapeHtml(residue.chain_id)} · sequence ${escapeHtml(residue.sequence_number.raw)} · ${residue.backbone_only ? 'backbone contact' : 'residue contact'} · flow ${escapeHtml(layer.flow_indices[index].raw)}<br>${escapeHtml(residue.numbering_provenance)} · ${escapeHtml(residue.numbering_validation)}</span></li>`).join('') || '<li>No residues exported for this layer.</li>';
    $('pc-layer-detail').innerHTML = `<dl>
      <div><dt>Stable layer ID</dt><dd><code>${escapeHtml(layer.layer_id)}</code></dd></div>
      <div><dt>MOLE source interval</dt><dd>[${escapeHtml(layer.geometry.StartDistance.raw)}, ${escapeHtml(layer.geometry.EndDistance.raw)}) _source_units</dd></div>
      <div><dt>${escapeHtml(this.layers.property.name)}</dt><dd>${escapeHtml(value.raw ?? '—')} · ${escapeHtml(value.unit)}</dd></div>
      <div><dt>Precision / missingness</dt><dd>${value.source_precision ? `${value.source_precision.decimal_places} decimal places · source lexeme` : '—'} · ${escapeHtml(missingText(value))}</dd></div>
      <div><dt>Source flags</dt><dd>LocalMinimum=${escapeHtml(String(layer.flags.LocalMinimum.raw))}; Bottleneck=${escapeHtml(String(layer.flags.Bottleneck.raw))}${layer.flags.Bottleneck.missing_reason ? ` (${escapeHtml(layer.flags.Bottleneck.missing_reason)})` : ''}</dd></div>
      <div><dt>Mapped source points</dt><dd>${layer.point_indices.length ? layer.point_indices.join(', ') : 'None · zero-width/direct-inspection marker'}</dd></div>
    </dl><h4>Residue information</h4><ul class="pc-residues">${residues}</ul>
    <p class="pc-scope-note">Residue numbering is preserved as exported. Parent-protein highlighting is not inferred from equal residue numbers; Mol* selection uses validated centerline point identity.</p>`;
  }

  async renderPlot() {
    if (!this.layers) return;
    await renderLayerPropertyPlot($('pc-layer-plot'), this.layers, this.scalar, this.selectedLayerId,
      layerId => this.selectLayer(layerId, 'layer property plot'));
  }

  async selectLayer(layerId, source = 'layer table') {
    const layers = this.layers;
    if (!layers?.layers.some(layer => layer.layer_id === layerId)) return;
    const generation = this.generation;
    const layerGeneration = ++this.layerGeneration;
    const memberId = this.state.selectedId;
    const datasetId = this.state.payload?.dataset.id;
    const contentKey = this.descriptor.content_key;
    this.selectedLayerId = layerId;
    this.state.selectionSource = source;
    this.renderLayers();
    await this.renderPlot();
    const current = () => layerGeneration === this.layerGeneration
      && this.currentSelection(generation, memberId, datasetId, contentKey);
    if (!current()) return;
    const layer = layers.layers.find(item => item.layer_id === layerId);
    await this.state.viewer.selectLayer(memberId,
      layer.point_indices.length ? layer.point_indices : layer.marker_point_indices, layerId);
    if (!current()) return;
    renderSelected(this.state);
  }

  async applyTunnelColors() {
    const mode = `${this.descriptor.content_key}:${this.colorNamespace}:${this.property}`;
    if (this.appliedColorMode === mode) return;
    const generation = ++this.colorGeneration;
    if (this.colorNamespace === 'palette') {
      this.state.colors = { ...this.paletteColors };
      $('pc-color-legend').textContent = 'Categorical tunnel palette · geometry identity only';
      $('pc-color-legend').title = 'No physicochemical property is applied to molecular colors.';
      await this.updateAppearance(generation);
      if (generation === this.colorGeneration) this.appliedColorMode = mode;
      return;
    }
    const contentKey = this.descriptor.content_key;
    const datasetId = this.state.payload.dataset.id;
    const members = this.state.payload.analysis.members;
    const registry = this.descriptor.property_registry.find(item => item.name === this.property);
    try {
      const summaries = await Promise.all(members.map(async member => {
        const id = member.tunnel_id;
        if (!this.descriptor.members[id]) return null;
        const url = `/api/datasets/${encodeURIComponent(datasetId)}/physicochemistry/${encodeURIComponent(id)}/summary`;
        return this.cached(this.summaryCache, `${contentKey}:${id}:summary`, url);
      }));
      if (generation !== this.colorGeneration) return;
      const values = summaries.map(summary => summary?.namespaces[this.colorNamespace].properties[this.property] || null);
      const domain = propertyDomain(values.map(value => value?.value), registry.legend_scale);
      const colors = {}, missing = [];
      members.forEach((member, index) => {
        const value = values[index];
        colors[member.tunnel_id] = Number.isFinite(value?.value) ? propertyColor(value.value, domain) : PC_MISSING_COLOR;
        if (!Number.isFinite(value?.value)) {
          missing.push(`${member.tunnel_id}: ${value?.missing_reason || 'no physicochemistry record'}`);
        }
      });
      this.state.colors = colors;
      const namespaceLabel = this.colorNamespace === 'summary' ? 'Original MOLE summary' : 'MOLE layer-weighted';
      $('pc-color-legend').textContent = domain
        ? `${namespaceLabel} · ${this.property} · ${registry.unit} · range ${domain.actualMin} to ${domain.actualMax} · grey = unavailable (${missing.length})`
        : `${namespaceLabel} · ${this.property} · all values unavailable; grey is not zero (${missing.length})`;
      $('pc-color-legend').title = `${registry.label}. Missing: ${missing.join('; ') || 'none'}. Scale is specific to this property and namespace.`;
      await this.updateAppearance(generation);
      if (generation === this.colorGeneration) this.appliedColorMode = mode;
    } catch (error) {
      if (generation === this.colorGeneration) this.notify('Property colouring error', error.message, true);
    }
  }

  async updateAppearance(generation) {
    const colors = { ...this.state.colors };
    const update = async () => {
      if (generation !== this.colorGeneration) return;
      await this.state.viewer.setTunnelColors(colors);
      if (generation !== this.colorGeneration) return;
      renderTunnelList(this.state);
      renderMetrics(this.state);
      renderSelected(this.state);
      await this.state.refreshLegacyPlots?.();
    };
    // A queued newer update always gets the final word, even if an older Mol* commit finishes late.
    this.appearanceQueue = this.appearanceQueue.catch(() => {}).then(update);
    return this.appearanceQueue;
  }

  async setProperty(property) {
    if (!this.descriptor.property_registry.some(item => item.name === property)) return;
    const started = performance.now();
    this.property = property;
    this.start = 0;
    await this.selectTunnel(this.state.selectedId);
    this.metrics.interactions.push({ kind: 'property_switch', property, milliseconds: performance.now() - started });
  }

  async showRawCharge() {
    if (!this.summary) return;
    const generation = this.generation;
    const datasetId = this.state.payload.dataset.id;
    const memberId = this.state.selectedId;
    const contentKey = this.descriptor.content_key;
    const url = `/api/datasets/${encodeURIComponent(datasetId)}/physicochemistry/${encodeURIComponent(memberId)}/scalar-fields/mole:Charge?view=raw&start=0&limit=10000`;
    const raw = await this.cached(this.cache, `${contentKey}:${memberId}:raw`, url);
    if (!this.currentSelection(generation, memberId, datasetId, contentKey)) return;
    showScalarProvenance(raw);
  }

  populateExports() {
    const datasetId = this.state.payload.dataset.id;
    $('pc-export-links').innerHTML = this.descriptor.export_documents.map(name =>
      `<a class="export-link" href="/api/datasets/${encodeURIComponent(datasetId)}/physicochemistry/exports/${encodeURIComponent(name)}" data-dataset-id="${escapeHtml(datasetId)}" download="${escapeHtml(name)}">${escapeHtml(name.replace('physicochemistry_', 'PC '))}</a>`
    ).join('');
  }

  attach() {
    $('pc-property').addEventListener('change', event => this.setProperty(event.target.value));
    $('pc-color-namespace').addEventListener('change', event => {
      this.colorNamespace = event.target.value;
      this.applyTunnelColors();
    });
    $('pc-layer-body').addEventListener('click', event => {
      const row = event.target.closest('[data-pc-layer]');
      if (row) this.selectLayer(row.dataset.pcLayer, 'layer table');
    });
    $('pc-layer-body').addEventListener('keydown', event => {
      const row = event.target.closest('[data-pc-layer]');
      if (row && (event.key === 'Enter' || event.key === ' ')) {
        event.preventDefault(); this.selectLayer(row.dataset.pcLayer, 'layer table');
      }
    });
    $('pc-page-prev').addEventListener('click', () => {
      this.start = Math.max(0, this.start - this.limit); this.selectTunnel(this.state.selectedId);
    });
    $('pc-page-next').addEventListener('click', () => {
      if (this.layers?.has_more) { this.start = this.layers.next_start; this.selectTunnel(this.state.selectedId); }
    });
    $('pc-open-provenance').addEventListener('click', () => {
      if (this.summary) showPhysicochemistryProvenance(this.summary);
    });
    $('pc-raw-charge').addEventListener('click', () => this.showRawCharge().catch(error =>
      this.notify('Raw Charge provenance error', error.message, true)));
  }
}
