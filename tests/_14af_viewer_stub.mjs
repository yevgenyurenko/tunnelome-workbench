// Deterministic stand-in for the Mol* viewport. It mirrors the contract app.js relies on
// (load/select/proteinsReady/sceneManifest + generation-guarded background structure loading)
// and exposes gates through globalThis.__viewerHooks so tests control asynchronous ordering.
export class MolecularViewport {
  constructor(element, onSelect) {
    this.element = element; this.onSelect = onSelect;
    this.sceneManifest = []; this.calls = []; this.datasetId = null;
    this.proteinsReady = Promise.resolve(); this.generation = 0;
    this.selectedTunnelId = null; this.selectedLayerId = null;
  }
  get hooks() { return globalThis.__viewerHooks || {}; }
  async initialize() {}
  async load(payload, colors, options = {}) {
    this.calls.push(['load', payload.dataset.id]);
    if (this.hooks.beforeLoad) await this.hooks.beforeLoad(payload);
    const generation = ++this.generation;
    this.datasetId = payload.dataset.id;
    this.sceneManifest = payload.analysis.members.map(member => ({ tunnelId: member.tunnel_id, datasetId: payload.dataset.id }));
    this.selectedTunnelId = options.selectedId || null;
    const ids = (payload.structures || []).map(structure => structure.structure_id);
    if (ids.length) await options.getStructure(ids[0]);
    this.proteinsReady = (async () => {
      for (const structureId of ids.slice(1)) {
        if (this.generation !== generation) return;
        try {
          await options.getStructure(structureId);
          if (this.generation !== generation) return;
          if (options.onStructureLoaded) options.onStructureLoaded(structureId);
        } catch (error) {
          if (this.generation !== generation) return;
          if (options.onStructureError) options.onStructureError(error);
        }
      }
    })();
  }
  async invalidate() {
    this.calls.push(['invalidate']);
    this.generation += 1; this.datasetId = null; this.sceneManifest = [];
    this.selectedTunnelId = null; this.selectedLayerId = null; this.proteinsReady = Promise.resolve();
  }
  async select(id) {
    this.calls.push(['select', id]);
    if (this.hooks.beforeSelect) await this.hooks.beforeSelect(id);
    this.selectedTunnelId = id;
  }
  async selectLayer(member, points, layer) { this.selectedLayerId = layer; }
  async setTunnelColors() {}
  setVisibility() {}
  resetCamera() {}
  focus() {}
}
