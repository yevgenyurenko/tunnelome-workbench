import { bottleneckPdb, centerlinePdb, hexToInt } from './geometry.js';

export class MolecularViewport {
  constructor(element, onSelect) {
    this.element = element;
    this.onSelect = onSelect;
    this.records = [];
    this.sceneManifest = [];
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
      if (record) this.onSelect(record.tunnelId, '3D viewer');
    });
  }

  async loadPdb(text, label, color, presetName = 'auto') {
    const data = await this.plugin.builders.data.rawData({ data: text, label });
    const trajectory = await this.plugin.builders.structure.parseTrajectory(data, 'pdb');
    return this.plugin.builders.structure.hierarchy.applyPreset(trajectory, 'default', {
      showUnitcell: false,
      representationPreset: presetName,
      representationPresetParams: {
        ignoreHydrogens: true,
        theme: { globalName: 'uniform', globalColorParams: { value: color } },
      },
    });
  }

  async load(payload, colors) {
    if (!this.viewer) await this.initialize();
    await this.plugin.clear();
    if (this.plugin.canvas3d) {
      this.plugin.canvas3d.setProps({ renderer: { backgroundColor: 0x102d3a } });
    }
    this.records = [];
    this.sceneManifest = [];
    const structures = new Map(payload.structures.map(item => [item.tunnel_id, item]));
    for (const member of payload.analysis.members) {
      const structure = structures.get(member.tunnel_id);
      if (!structure) throw new Error(`No aligned structure supplied for ${member.tunnel_id}.`);
      const color = hexToInt(colors[member.tunnel_id]);
      const linePdb = centerlinePdb(member);
      const markerPdb = bottleneckPdb(member);
      const protein = await this.loadPdb(structure.data, `${member.pdb_id.toUpperCase()} aligned structure`, 0x9eb4bd, 'polymer-cartoon');
      this.register(member.tunnel_id, 'protein', protein);
      const centerline = await this.loadPdb(linePdb, `${member.tunnel_id} centerline`, color, 'atomic-detail');
      this.register(member.tunnel_id, 'centerline', centerline);
      const marker = await this.loadPdb(markerPdb, `${member.tunnel_id} bottleneck`, 0xf4c36a, 'atomic-detail');
      this.register(member.tunnel_id, 'marker', marker);
      this.sceneManifest.push({
        tunnelId: member.tunnel_id,
        structureSha256: structure.sha256,
        frameReferenceId: structure.frame_reference_id,
        centerlinePdb: linePdb,
        bottleneckPdb: markerPdb,
      });
    }
    this.fitCamera(false);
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
      const visible = visibility[record.tunnelId] !== false && groups[record.kind];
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

  lociFor(tunnelId) {
    const record = this.records.find(item => item.tunnelId === tunnelId && item.kind === 'centerline');
    if (!record) return null;
    const structure = record.structureData;
    const elements = structure.units.map(unit => ({ unit, indices: unit.elements }));
    return { kind: 'element-loci', structure, elements };
  }

  async select(tunnelId) {
    if (!this.plugin) return;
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
    const record = this.records.find(item => item.tunnelId === tunnelId && item.kind === kind);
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
