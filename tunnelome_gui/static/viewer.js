import { bottleneckPdb, centerlinePdb, hexToInt } from './geometry.js';

export class MolecularViewport {
  constructor(element, onSelect) {
    this.element = element;
    this.onSelect = onSelect;
    this.records = [];
    this.sceneManifest = [];
    this.proteinByStructure = new Map();
    this.proteinPromises = new Map();
    this.memberStructure = new Map();
    this.memberById = new Map();
    this.structureMeta = new Map();
    this.getStructure = null;
    this.selectedTunnelId = null;
    this.selectedLayerId = null;
    this.selectedLayerLoci = null;
    this.backgroundError = null;
    this.proteinsReady = Promise.resolve();
    this.loadGeneration = 0;
  }

  async initialize() {
    if (!window.molstar?.Viewer) throw new Error('Mol* did not load. Check static/vendor/molstar/molstar.js and reload.');
    this.viewer = await window.molstar.Viewer.create(this.element, {
      layoutIsExpanded: false, layoutShowControls: false, layoutShowRemoteState: false,
      layoutShowSequence: false, layoutShowLog: false, layoutShowLeftPanel: false,
      collapseLeftPanel: true, collapseRightPanel: true, viewportShowExpand: false,
      viewportShowControls: true, viewportShowSettings: false,
      viewportShowSelectionMode: false, viewportShowAnimation: false,
    });
    this.plugin = this.viewer.plugin;
    this.plugin.behaviors.interaction.click.subscribe(event => {
      const loci = event?.current?.loci;
      const structure = loci?.structure;
      if (!structure) return;
      const record = this.records.find(item => item.structureData === structure || item.structureData?.id === structure.id);
      if (!record) return;
      if (record.kind === 'protein') {
        const candidates = record.tunnelIds || [];
        const tunnelId = candidates.includes(this.selectedTunnelId) ? this.selectedTunnelId : candidates[0];
        if (tunnelId) this.onSelect(tunnelId, '3D viewer');
      } else {
        this.onSelect(record.tunnelId, '3D viewer', { pointIndex: this.pointIndexFromLoci(loci) });
      }
    });
  }

  async loadStructure(text, format, label, color, presetName = 'auto') {
    const data = await this.plugin.builders.data.rawData({ data: text, label });
    const parseFormat = format === 'mmcif' ? 'mmcif' : 'pdb';
    const trajectory = await this.plugin.builders.structure.parseTrajectory(data, parseFormat);
    return this.plugin.builders.structure.hierarchy.applyPreset(trajectory, 'default', {
      showUnitcell: false,
      representationPreset: presetName,
      representationPresetParams: {
        ignoreHydrogens: true,
        theme: { globalName: 'uniform', globalColorParams: { value: color } },
      },
    });
  }

  async loadPdb(text, label, color, presetName = 'auto') {
    return this.loadStructure(text, 'pdb', label, color, presetName);
  }

  async load(payload, colors, options = {}) {
    if (!this.viewer) await this.initialize();
    await this.plugin.clear();
    if (this.plugin.canvas3d) {
      this.plugin.canvas3d.setProps({ renderer: { backgroundColor: 0x102d3a } });
    }
    this.records = [];
    this.sceneManifest = [];
    this.proteinByStructure = new Map();
    this.proteinPromises = new Map();
    this.proteinByStructureGeneration = new Map();
    this.loadGeneration += 1;
    const generation = this.loadGeneration;
    this.memberStructure = new Map();
    this.memberById = new Map();
    this.structureMeta = new Map((payload.structures || []).map(item => [item.structure_id, item]));
    this.getStructure = options.getStructure || null;
    this.selectedTunnelId = options.selectedId || null;
    this.selectedLayerId = null;
    this.selectedLayerLoci = null;
    this.backgroundError = null;
    const associations = payload.structure_associations || {};
    for (const member of payload.analysis.members) {
      this.memberById.set(member.tunnel_id, member);
      const structureId = associations[member.tunnel_id];
      if (!structureId || !this.structureMeta.has(structureId)) {
        throw new Error(`No aligned structure association supplied for ${member.tunnel_id}.`);
      }
      this.memberStructure.set(member.tunnel_id, structureId);
      const color = hexToInt(colors[member.tunnel_id]);
      const linePdb = centerlinePdb(member);
      const markerPdb = bottleneckPdb(member);
      const centerline = await this.loadPdb(linePdb, `${member.tunnel_id} centerline`, color, 'atomic-detail');
      this.register(member.tunnel_id, 'centerline', centerline);
      const marker = await this.loadPdb(markerPdb, `${member.tunnel_id} bottleneck`, 0xf4c36a, 'atomic-detail');
      this.register(member.tunnel_id, 'marker', marker);
      const structure = this.structureMeta.get(structureId);
      this.sceneManifest.push({
        tunnelId: member.tunnel_id,
        structureId,
        structureSha256: structure.sha256,
        frameReferenceId: structure.frame_reference_id,
        centerlinePdb: linePdb,
        bottleneckPdb: markerPdb,
      });
    }
    const firstStructure = this.memberStructure.get(this.selectedTunnelId) || this.memberStructure.values().next().value;
    if (firstStructure) await this.ensureProtein(firstStructure, generation);
    this.fitCamera(false);
    const remaining = [...this.structureMeta.keys()].filter(structureId => !this.proteinByStructure.has(structureId));
    this.proteinsReady = this.loadRemainingProteins(remaining, options.onStructureLoaded, options.onStructureError, generation)
      .finally(() => { if (this.loadGeneration === generation) this.fitCamera(false); });
  }

  // 14A-V: discard whatever scene exists (possibly partial or belonging to another dataset) and stop
  // background structure loading, so a failed load can never leave stale geometry on screen.
  async invalidate() {
    this.loadGeneration += 1;
    this.records = [];
    this.sceneManifest = [];
    this.proteinByStructure = new Map();
    this.proteinPromises = new Map();
    this.proteinByStructureGeneration = new Map();
    this.memberStructure = new Map();
    this.memberById = new Map();
    this.structureMeta = new Map();
    this.getStructure = null;
    this.selectedTunnelId = null;
    this.selectedLayerId = null;
    this.selectedLayerLoci = null;
    this.proteinsReady = Promise.resolve();
    if (this.plugin) await this.plugin.clear();
  }

  async loadRemainingProteins(structureIds, onLoaded, onError, generation = this.loadGeneration) {
    for (const structureId of structureIds) {
      if (this.loadGeneration !== generation) return;
      try {
        await this.ensureProtein(structureId, generation);
        if (this.loadGeneration !== generation) return;
        if (onLoaded) onLoaded(structureId);
      } catch (error) {
        if (this.loadGeneration !== generation) return;
        this.backgroundError = error;
        if (onError) onError(error);
        throw error;
      }
    }
  }

  async ensureProtein(structureId, generation = this.loadGeneration) {
    if (this.loadGeneration !== generation) return null;
    if (this.proteinByStructure.has(structureId)) return this.proteinByStructure.get(structureId);
    if (this.proteinPromises.has(structureId)) return this.proteinPromises.get(structureId);
    const promise = (async () => {
      const structure = this.structureMeta.get(structureId);
      if (!structure) throw new Error(`Unknown aligned structure ${structureId}.`);
      if (!this.getStructure) throw new Error(`No lazy structure loader configured for ${structureId}.`);
      const fetched = await this.getStructure(structureId);
      if (this.loadGeneration !== generation) return null;
      if (fetched.sha256 !== structure.sha256 || fetched.frame_reference_id !== structure.frame_reference_id) {
        throw new Error(`Aligned structure metadata mismatch for ${structureId}.`);
      }
      const format = String(fetched.format || structure.format || 'pdb').toLowerCase();
      if (structure.format && fetched.format && structure.format !== fetched.format) {
        throw new Error(`Aligned structure format mismatch for ${structureId}.`);
      }
      if (format !== 'pdb' && format !== 'mmcif') {
        throw new Error(`Unsupported aligned structure format for ${structureId}: ${format}.`);
      }
      const label = `${String(structure.pdb_id).toUpperCase()} aligned structure (${structureId}, ${format.toUpperCase()})`;
      const preset = await this.loadStructure(fetched.data, format, label, 0x9eb4bd, 'polymer-cartoon');
      if (this.loadGeneration !== generation) return null;
      const structureData = preset.structure.cell?.obj?.data || preset.structure.obj?.data;
      if (!preset?.structure?.ref || !structureData) {
        throw new Error(`Mol* did not create protein representation for ${structureId}.`);
      }
      const record = {
        structureId,
        kind: 'protein',
        tunnelIds: [...structure.tunnel_ids],
        preset,
        structureData,
        rootRef: preset.structure.ref,
      };
      this.records.push(record);
      this.proteinByStructure.set(structureId, record);
      return record;
    })();
    this.proteinPromises.set(structureId, promise);
    try {
      return await promise;
    } catch (error) {
      this.proteinPromises.delete(structureId);
      throw error;
    }
  }

  computeSceneSphere() {
    const min = [Infinity, Infinity, Infinity];
    const max = [-Infinity, -Infinity, -Infinity];
    let count = 0;
    for (const record of this.records) {
      for (const unit of record.structureData.units) {
        const conformation = unit.conformation;
        for (let i = 0; i < unit.elements.length; i++) {
          const element = unit.elements[i];
          const x = conformation.x(element);
          const y = conformation.y(element);
          const z = conformation.z(element);
          if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z)) continue;
          if (x < min[0]) min[0] = x;
          if (y < min[1]) min[1] = y;
          if (z < min[2]) min[2] = z;
          if (x > max[0]) max[0] = x;
          if (y > max[1]) max[1] = y;
          if (z > max[2]) max[2] = z;
          count++;
        }
      }
    }
    if (!count) return { center: [0, 0, 0], radius: 10 };
    const center = [(min[0] + max[0]) / 2, (min[1] + max[1]) / 2, (min[2] + max[2]) / 2];
    let maxDistanceSq = 0;
    for (const record of this.records) {
      for (const unit of record.structureData.units) {
        const conformation = unit.conformation;
        for (let i = 0; i < unit.elements.length; i++) {
          const element = unit.elements[i];
          const dx = conformation.x(element) - center[0];
          const dy = conformation.y(element) - center[1];
          const dz = conformation.z(element) - center[2];
          const d2 = dx * dx + dy * dy + dz * dz;
          if (d2 > maxDistanceSq) maxDistanceSq = d2;
        }
      }
    }
    return { center, radius: Math.max(Math.sqrt(maxDistanceSq) * 1.02, 0.5) };
  }

  fitCamera(animate = true) {
    if (!this.plugin?.canvas3d) return;
    const { center, radius } = this.computeSceneSphere();
    const snapshot = this.plugin.canvas3d.camera.getInvariantFocus(center, radius, [0, 1, 0], [0, 0, 1]);
    this.fittedSnapshot = snapshot;
    this.plugin.canvas3d.requestCameraReset({ snapshot, durationMs: animate ? 250 : 0 });
  }

  register(tunnelId, kind, preset) {
    if (!preset?.structure?.ref) throw new Error(`Mol* did not create ${kind} for ${tunnelId}.`);
    const structureData = preset.structure.cell?.obj?.data || preset.structure.obj?.data;
    if (!structureData) throw new Error(`Mol* did not expose structure data for ${tunnelId}.`);
    this.records.push({ tunnelId, kind, preset, structureData, rootRef: preset.structure.ref });
  }

  setVisibility(visibility, groups) {
    for (const record of this.records) {
      let visible;
      if (record.kind === 'protein') {
        visible = Boolean(groups.protein) && (record.tunnelIds || []).some(id => visibility[id] !== false);
      } else {
        visible = visibility[record.tunnelId] !== false && Boolean(groups[record.kind]);
      }
      this.setSubtreeVisibility(record.rootRef, visible);
    }
  }

  setSubtreeVisibility(rootRef, visible) {
    const visit = ref => {
      const cell = this.plugin.state.data.cells.get(ref);
      if (cell) this.plugin.state.data.updateCellState(ref, { isHidden: !visible });
      const children = this.plugin.state.data.tree.children.get(ref);
      if (children) children.forEach(visit);
    };
    visit(rootRef);
  }

  pointIndexFromLoci(loci) {
    const first = loci?.elements?.[0];
    if (!first) return null;
    const indices = first.indices;
    const offset = typeof indices?.getAt === 'function' ? indices.getAt(0) : indices?.[0];
    return Number.isInteger(offset) ? first.unit.elements[offset] : null;
  }

  lociFor(tunnelId) {
    const record = this.records.find(item => item.tunnelId === tunnelId && item.kind === 'centerline');
    if (!record) return null;
    const structure = record.structureData;
    const elements = structure.units.map(unit => ({ unit, indices: unit.elements }));
    return { kind: 'element-loci', structure, elements };
  }

  lociForPoints(tunnelId, pointIndices) {
    const record = this.records.find(item => item.tunnelId === tunnelId && item.kind === 'centerline');
    if (!record) return null;
    const wanted = new Set(pointIndices);
    const elements = record.structureData.units.map(unit => ({
      unit, indices: unit.elements.filter(element => wanted.has(element)),
    })).filter(item => item.indices.length);
    return elements.length ? { kind: 'element-loci', structure: record.structureData, elements } : null;
  }

  async selectLayer(tunnelId, pointIndices, layerId) {
    this.selectedLayerId = layerId;
    this.selectedLayerLoci = this.lociForPoints(tunnelId, pointIndices);
    this.plugin?.managers.interactivity.lociSelects.deselectAll();
    if (this.selectedLayerLoci) {
      this.plugin.managers.interactivity.lociSelects.select({ loci: this.selectedLayerLoci });
    }
    return this.selectedLayerLoci !== null;
  }

  async setTunnelColors(colors) {
    const updates = [];
    for (const record of this.records) {
      if (record.kind !== 'centerline') continue;
      const value = hexToInt(colors[record.tunnelId] || '#87949a');
      for (const selector of Object.values(record.preset.representation?.representations || {})) {
        const values = selector.cell?.params?.values;
        if (!values?.colorTheme?.params || values.colorTheme.params.value === value) continue;
        const params = { ...values, colorTheme: { ...values.colorTheme,
          params: { ...values.colorTheme.params, value } } };
        updates.push(this.plugin.state.data.build().to(selector).update(params).commit());
      }
    }
    await Promise.all(updates);
    for (const item of this.sceneManifest) item.propertyColor = colors[item.tunnelId] || '#87949a';
  }

  async select(tunnelId) {
    if (!this.plugin) return;
    this.selectedTunnelId = tunnelId;
    this.selectedLayerId = null;
    this.selectedLayerLoci = null;
    const structureId = this.memberStructure.get(tunnelId);
    if (structureId && !this.proteinByStructure.has(structureId)) {
      try {
        await this.ensureProtein(structureId);
      } catch (error) {
        this.backgroundError = error;
        throw error;
      }
    }
    this.plugin.managers.interactivity.lociSelects.deselectAll();
    const updates = [];
    for (const record of this.records) {
      if (record.kind !== 'centerline' && record.kind !== 'marker') continue;
      const selected = record.tunnelId === tunnelId;
      const sizeFactor = record.kind === 'centerline' ? (selected ? 0.28 : 0.15) : (selected ? 0.38 : 0.28);
      updates.push(this.updateRepresentationSize(record, sizeFactor));
    }
    await Promise.all(updates);
  }

  async updateRepresentationSize(record, sizeFactor) {
    for (const selector of Object.values(record.preset.representation?.representations || {})) {
      const values = selector.cell?.params?.values;
      if (!values?.type?.params || values.type.params.sizeFactor === sizeFactor) continue;
      const params = { ...values, type: { ...values.type, params: { ...values.type.params, sizeFactor } } };
      await this.plugin.state.data.build().to(selector).update(params).commit();
    }
  }

  resetCamera() {
    if (!this.plugin?.canvas3d) return;
    if (this.fittedSnapshot) {
      this.plugin.canvas3d.requestCameraReset({ snapshot: this.fittedSnapshot, durationMs: 250 });
    } else {
      this.fitCamera(true);
    }
  }

  focus(tunnelId) {
    const loci = this.lociFor(tunnelId);
    if (loci) this.plugin.managers.camera.focusLoci(loci);
  }

  getCoordinates(tunnelId, kind = 'centerline') {
    let record;
    if (kind === 'protein') {
      const structureId = this.memberStructure.get(tunnelId);
      record = structureId ? this.proteinByStructure.get(structureId) : null;
    } else {
      record = this.records.find(item => item.tunnelId === tunnelId && item.kind === kind);
    }
    if (!record) return [];
    return record.structureData.units.flatMap(unit => {
      const conformation = unit.conformation;
      return Array.from({ length: unit.elements.length }, (_, index) => {
        const element = unit.elements[index];
        return [conformation.x(element), conformation.y(element), conformation.z(element)];
      });
    });
  }

  getSceneManifest() {
    return this.sceneManifest;
  }
}
