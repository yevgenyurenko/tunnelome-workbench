import assert from 'node:assert/strict';
import fs from 'node:fs';

const [fixturePath, outputPath] = process.argv.slice(2);
const fixture = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));
const results = [];

class Element {
  constructor(id = '') {
    this.id = id; this.innerHTML = ''; this.textContent = ''; this.value = '';
    this.hidden = false; this.disabled = false; this.data = null; this.layout = null;
    this.style = {}; this.dataset = {}; this.attributes = {}; this.listeners = {};
    this.classList = { toggle: () => {} };
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name]; }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener() {}
  removeAllListeners() { this.listeners = {}; }
  on(name, callback) { this.listeners[name] = callback; }
  closest() { return this; }
  querySelector() { return new Element(); }
  showModal() {}
}
const elements = new Map();
const byId = id => {
  if (!elements.has(id)) elements.set(id, new Element(id));
  return elements.get(id);
};
globalThis.document = {
  getElementById: byId,
  querySelectorAll: () => [],
  querySelector: () => new Element(),
};
let plotlyGate = null;
globalThis.window = { Plotly: {
  purge: element => { element.data = null; element.layout = null; },
  react: async (element, data, layout) => {
    element.data = data; element.layout = layout;
    if (plotlyGate) await plotlyGate.promise;
  },
} };

const { PhysicochemistryWorkspace } = await import('../tunnelome_gui/static/physicochemistry.js');
const clone = value => structuredClone(value);
const deferred = () => {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
};
const tick = () => new Promise(resolve => setTimeout(resolve, 0));

function response(dataset, memberId, url) {
  const record = dataset.responses[memberId];
  if (!record) throw new Error(`physicochemistry_not_available: ${memberId}`);
  if (url.endsWith('/summary')) return record.summary;
  if (url.includes('/layers?')) {
    const property = new URL(url, 'http://local').searchParams.get('property');
    return record.layers[property];
  }
  if (url.includes('/scalar-fields/')) return record.scalar;
  throw new Error(`Unexpected test URL: ${url}`);
}

function makeWorkspace(key, fetcher = null) {
  const dataset = fixture.datasets[key];
  const payload = clone(dataset.payload);
  const palette = Object.fromEntries(payload.analysis.members.map((m, i) => [m.tunnel_id, `#00000${i + 1}`]));
  const state = {
    payload, selectedId: payload.analysis.members[0].tunnel_id,
    colors: { ...palette }, visibility: {}, filters: {}, sort: { key: 'pdb_id', direction: 1 },
    structureAssociations: payload.structure_associations || {}, selectionSource: '14A-R test',
    viewer: {
      selectedLayerId: 'stale-layer', layerCalls: [], colorCalls: [],
      selectLayer: async (member, points, layer) => {
        state.viewer.selectedLayerId = layer;
        state.viewer.layerCalls.push({ member, points, layer });
      },
      setTunnelColors: async colors => { state.viewer.colorCalls.push(clone(colors)); },
    },
    refreshLegacyPlots: async () => {},
  };
  const notices = [];
  const fetchJson = fetcher || (async url => clone(response(dataset, state.selectedIdFromUrl?.(url) || memberFromUrl(url), url)));
  function memberFromUrl(url) {
    const parts = new URL(url, 'http://local').pathname.split('/');
    return decodeURIComponent(parts[parts.indexOf('physicochemistry') + 1]);
  }
  const pc = new PhysicochemistryWorkspace(state, fetcher, (...args) => notices.push(args));
  pc.reset(payload);
  return { dataset, pc, state, palette, notices, memberFromUrl };
}

async function test(name, body) {
  try {
    await body();
    results.push({ name, status: 'PASS' });
    console.log(`PASS ${name}`);
  } catch (error) {
    results.push({ name, status: 'FAIL', detail: error.stack });
    console.error(`FAIL ${name}: ${error.message}`);
  }
}

function immediateFetch(context) {
  return async url => clone(response(context.dataset, context.memberFromUrl(url), url));
}

await test('C3 property-bearing -> missing -> property-bearing clears all stale state', async () => {
  const context = makeWorkspace('c3');
  const { pc, state, palette } = context;
  pc.fetchJson = immediateFetch(context);
  const present = 'syc4A00_tunnel_2';
  const missing = 'syc5A00_tunnel_1';
  state.selectedId = present;
  await pc.selectTunnel(present);
  assert.equal(pc.summary.identity.member_id, present);
  assert.equal(pc.summary.namespaces.summary.properties.Hydropathy.raw, '0.18');
  pc.colorNamespace = 'summary';
  await pc.applyTunnelColors();
  state.selectedId = missing;
  const generation = pc.generation;
  await pc.selectTunnel(missing);
  assert.ok(pc.generation > generation);
  assert.equal(pc.summary, null);
  assert.equal(pc.layers, null);
  assert.equal(pc.scalar, null);
  assert.equal(pc.selectedLayerId, null);
  assert.equal(state.viewer.selectedLayerId, null);
  assert.match(byId('pc-member-title').textContent, /unavailable/i);
  assert.match(byId('pc-summary-namespaces').innerHTML, /no physicochemistry record/i);
  assert.match(byId('pc-charge-note').textContent, /not zero/i);
  assert.equal(state.colors[missing], '#87949a');
  assert.notDeepEqual(state.colors, palette);
  assert.equal(context.notices.length, 0);
  state.selectedId = present;
  await pc.selectTunnel(present);
  assert.equal(pc.summary.identity.member_id, present);
  assert.equal(pc.summary.namespaces.summary.properties.Hydropathy.raw, '0.18');
  assert.ok(pc.layers.layers.length > 0);
  assert.ok(pc.scalar.points.length > 0);
});

await test('C3 delayed responses cannot restore a property-bearing tunnel after missing selection', async () => {
  const context = makeWorkspace('c3');
  const { pc, state } = context;
  const pending = [];
  pc.fetchJson = url => {
    const gate = deferred();
    pending.push({ url, gate, member: context.memberFromUrl(url) });
    return gate.promise;
  };
  const present = 'syc4A00_tunnel_2';
  const missing = 'syc5A00_tunnel_1';
  state.selectedId = present;
  const oldSelection = pc.selectTunnel(present);
  await tick();
  assert.equal(pending.length, 3);
  state.selectedId = missing;
  await pc.selectTunnel(missing);
  for (const item of pending.slice().reverse()) item.gate.resolve(clone(response(context.dataset, item.member, item.url)));
  await oldSelection;
  assert.equal(pc.summary, null);
  assert.equal(pc.layers, null);
  assert.equal(pc.scalar, null);
  assert.match(byId('pc-member-title').textContent, /unavailable/i);
});

await test('C3 reordered responses and delayed Plotly completion cannot restore stale layers or colors', async () => {
  const context = makeWorkspace('c3');
  const { pc, state } = context;
  pc.fetchJson = immediateFetch(context);
  const present = 'syc4A00_tunnel_2';
  const missing = 'syc5A00_tunnel_1';
  plotlyGate = deferred();
  state.selectedId = present;
  const oldSelection = pc.selectTunnel(present);
  await tick(); await tick();
  state.selectedId = missing;
  await pc.selectTunnel(missing);
  plotlyGate.resolve();
  await oldSelection;
  plotlyGate = null;
  assert.equal(pc.summary, null);
  assert.equal(pc.selectedLayerId, null);
  assert.equal(state.viewer.selectedLayerId, null);
  assert.ok(!state.viewer.layerCalls.some(call => call.member === present && call.layer));
});

await test('dataset changes invalidate old requests and never preserve scientific values', async () => {
  const context = makeWorkspace('c3');
  const { pc, state } = context;
  const pending = [];
  const member = 'syc4A00_tunnel_1';
  state.selectedId = member;
  pc.fetchJson = immediateFetch(context);
  await pc.selectTunnel(member);
  assert.equal(pc.summary.identity.member_id, member);
  pc.cache.clear(); pc.summaryCache.clear();
  pc.fetchJson = url => {
    const gate = deferred(); pending.push({ url, gate, member: context.memberFromUrl(url) });
    return gate.promise;
  };
  const oldSelection = pc.selectTunnel(member);
  await tick();
  const oldRequests = pending.slice();
  context.dataset = fixture.datasets.c2;
  state.payload = clone(context.dataset.payload);
  state.selectedId = member;
  pc.reset(state.payload, true);
  assert.equal(pc.summary, null);
  assert.equal(pc.layers, null);
  assert.equal(pc.scalar, null);
  pc.fetchJson = immediateFetch(context);
  const currentSelection = pc.selectTunnel(member);
  await currentSelection;
  assert.equal(pc.summary.identity.member_id, member);
  assert.equal(pc.descriptor.content_key, context.dataset.payload.physicochemistry.content_key);
  for (const item of oldRequests.reverse()) item.gate.resolve(clone(response(fixture.datasets.c3, item.member, item.url)));
  await oldSelection;
  assert.equal(pc.descriptor.content_key, context.dataset.payload.physicochemistry.content_key);
  assert.equal(pc.summary.namespaces.summary.properties.Hydropathy.raw, '4.07');
});

await test('delayed layer selection cannot survive a dataset reset', async () => {
  const context = makeWorkspace('c3');
  const { pc, state } = context;
  pc.fetchJson = immediateFetch(context);
  const member = 'syc4A00_tunnel_1';
  state.selectedId = member;
  await pc.selectTunnel(member);
  const layerId = pc.layers.layers[1].layer_id;
  plotlyGate = deferred();
  const oldLayer = pc.selectLayer(layerId);
  await tick(); await tick();
  context.dataset = fixture.datasets.c2;
  state.payload = clone(context.dataset.payload);
  state.selectedId = member;
  pc.reset(state.payload, true);
  state.viewer.selectedLayerId = null; // MolecularViewport.load() clears this during the real dataset change.
  plotlyGate.resolve();
  await oldLayer;
  plotlyGate = null;
  assert.equal(pc.selectedLayerId, null);
  assert.equal(state.viewer.selectedLayerId, null);
  assert.ok(!state.viewer.layerCalls.some(call => call.layer === layerId));
});

await test('geometry-only dataset retains palette and explicit no-extension state', async () => {
  const context = makeWorkspace('c1');
  const { pc, state, palette } = context;
  let requests = 0;
  pc.fetchJson = async () => { requests += 1; throw new Error('unexpected PC request'); };
  const member = state.payload.analysis.members[0].tunnel_id;
  state.selectedId = member;
  await pc.selectTunnel(member);
  assert.equal(requests, 0);
  assert.equal(pc.summary, null);
  assert.equal(pc.layers, null);
  assert.equal(pc.scalar, null);
  assert.deepEqual(state.colors, palette);
  assert.equal(byId('pc-empty').hidden, false);
  assert.equal(byId('pc-content').hidden, true);
  assert.match(byId('pc-color-legend').textContent, /geometry identity only/i);
});

await test('C2 valid zero-length zero marker has a dark visible outline', async () => {
  const context = makeWorkspace('c2');
  const { pc, state } = context;
  pc.fetchJson = immediateFetch(context);
  const member = 'syc4A00_tunnel_1';
  state.selectedId = member;
  await pc.selectTunnel(member);
  await pc.setProperty('Charge');
  const index = pc.layers.layers.findIndex(layer => layer.zero_length && layer.value.value === 0);
  assert.ok(index >= 0, 'actual C2 fixture must contain a zero-length zero-valued layer');
  const trace = byId('pc-layer-plot').data.find(item => Array.isArray(item.marker?.symbol));
  assert.ok(trace);
  assert.equal(trace.marker.line.color, '#102d3a');
  assert.ok(trace.marker.line.width >= 1.5);
});

const summary = {
  status: results.every(result => result.status === 'PASS') ? 'PASS' : 'FAIL',
  pass: results.filter(result => result.status === 'PASS').length,
  fail: results.filter(result => result.status === 'FAIL').length,
  results,
};
fs.writeFileSync(outputPath, JSON.stringify(summary, null, 2) + '\n');
if (summary.fail) process.exitCode = 1;
