// Deterministic regression tests for 15A-APP-01 (dataset identity under concurrency).
// Runs the REAL app.js / ui.js / plots.js / physicochemistry.js against actual 14C and Demo A API
// payloads with a fake DOM; only the Mol* viewport is stubbed. Every network response is gated by the
// test, so no scenario depends on timing.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const [fixturePath, outputPath, staticDir] = process.argv.slice(2);
const fixture = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));
const results = [];
const clone = value => structuredClone(value);
const tick = () => new Promise(resolve => setTimeout(resolve, 0));
const settle = async (n = 6) => { for (let i = 0; i < n; i += 1) await tick(); };

// ------------------------------------------------------------------ fake DOM
class Element {
  constructor(id = '') {
    this.id = id; this.innerHTML = ''; this.textContent = ''; this._value = ''; this.hidden = false;
    this.disabled = false; this.data = null; this.layout = null; this.style = {}; this.dataset = {};
    this.attributes = {}; this.listeners = {}; this.options = []; this.classes = new Set(); this.open = false;
    this.classList = {
      toggle: (name, force) => { const on = force === undefined ? !this.classes.has(name) : !!force; on ? this.classes.add(name) : this.classes.delete(name); },
      contains: name => this.classes.has(name),
    };
  }
  get value() { return this._value; }
  set value(next) {
    const text = String(next);
    this._value = this.options.length && !this.options.some(option => option.value === text) ? '' : text;
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name]; }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(name, callback) { (this.listeners[name] ||= []).push(callback); }
  fire(name, event = {}) { return Promise.all((this.listeners[name] || []).map(callback => callback(event))); }
  on() {}
  removeAllListeners() {}
  replaceChildren(...children) { this.options = children; if (children.length && !children.some(c => c.value === this._value)) this._value = children[0].value; }
  closest() { return this; }
  querySelector() { return new Element(); }
  querySelectorAll() { return []; }
  focus() {}
  showModal() { this.open = true; }
  close() { this.open = false; }
}
const elements = new Map();
const byId = id => { if (!elements.has(id)) elements.set(id, new Element(id)); return elements.get(id); };
globalThis.document = { getElementById: byId, createElement: () => new Element(), querySelectorAll: () => [], querySelector: () => new Element() };
globalThis.window = {
  addEventListener() {},
  Plotly: {
    purge: element => { element.data = null; element.layout = null; },
    react: async (element, data, layout) => { element.data = data; element.layout = layout; },
  },
};

// ------------------------------------------------------------------ fake network
const datasets = {};
for (const [key, record] of Object.entries(fixture.datasets)) datasets[record.payload.dataset.id] = { key, ...record };
const a3 = fixture.a_tolerance_3;
const net = { log: [], posts: [], gates: [], failNext: [], catalog: { datasets: [{ id: 'synthetic', label: 'Synthetic', available: true }] } };
function respond(status, body) {
  return { ok: status < 400, status, json: async () => clone(body) };
}
function hold(predicate) {
  let release, reject;
  const promise = new Promise((res, rej) => { release = res; reject = rej; });
  const gate = { predicate, promise, release, reject, hits: [], consumed: false };
  net.gates.push(gate);
  return gate;
}
function physicochemistryBody(record, memberId, parsed) {
  const entry = record.responses[memberId];
  if (!entry) return respond(404, { error: `physicochemistry_not_available: ${memberId}` });
  if (parsed.pathname.endsWith('/summary')) return respond(200, entry.summary);
  if (parsed.pathname.endsWith('/layers')) return respond(200, entry.layers[parsed.searchParams.get('property')]);
  if (parsed.pathname.includes('/scalar-fields/')) return respond(200, entry.scalar);
  return respond(404, { error: `unexpected ${parsed.pathname}` });
}
globalThis.fetch = async (url, init = {}) => {
  const method = init.method || 'GET';
  net.log.push({ url, method });
  const gate = net.gates.find(candidate => !candidate.consumed && candidate.predicate(url, method));
  if (gate) { gate.consumed = true; gate.hits.push(url); await gate.promise; }
  const failure = net.failNext.findIndex(candidate => candidate.predicate(url, method));
  if (failure >= 0) { const { error } = net.failNext.splice(failure, 1)[0]; throw error; }
  const parsed = new URL(url, 'http://local');
  const parts = parsed.pathname.split('/').map(decodeURIComponent);
  if (method === 'POST' && parsed.pathname === '/api/datasets/open') {
    net.posts.push(init.body);
    const key = fixture.bundle_paths[JSON.parse(init.body).path];
    if (!key) return respond(400, { error: 'bundle not found' });
    const id = fixture.datasets[key].payload.dataset.id;
    if (!net.catalog.datasets.some(item => item.id === id)) net.catalog.datasets.push({ id, label: fixture.datasets[key].payload.dataset.label || id, available: true });
    return respond(200, { status: 'opened', dataset_id: id, catalog: net.catalog });
  }
  if (parsed.pathname === '/api/datasets') return respond(200, net.catalog);
  if (parts[1] === 'api' && parts[2] === 'datasets' && parts[3]) {
    const record = datasets[parts[3]];
    if (!record) return respond(404, { error: `Unknown dataset ${parts[3]}.` });
    if (parts.length === 4) {
      if (parsed.searchParams.get('absolute_tolerance') === '3' && parts[3] === a3.dataset.id) return respond(200, a3);
      return respond(200, record.payload);
    }
    if (parts[4] === 'structures') {
      const meta = record.payload.structures.find(item => item.structure_id === parts[5]);
      return meta ? respond(200, { structure_id: meta.structure_id, sha256: meta.sha256 }) : respond(404, { error: 'unknown structure' });
    }
    if (parts[4] === 'physicochemistry') return physicochemistryBody(record, parts[5], parsed);
  }
  return respond(404, { error: `Unhandled test URL ${url}` });
};

// ------------------------------------------------------------------ load the real application
const appUrl = pathToFileURL(path.join(staticDir, 'app.js')).href;
const hooks = globalThis.__viewerHooks = {};
await import(appUrl);
const app = globalThis.window.tunnelomeApp;
const { state } = app;
const idle = async () => { for (let i = 0; i < 400 && state.loading; i += 1) await tick(); assert.equal(state.loading, false, 'application stuck in loading state'); await settle(); };
await idle();

// ------------------------------------------------------------------ helpers
const ids = Object.fromEntries(Object.entries(fixture.datasets).map(([key, record]) => [key, record.payload.dataset.id]));
const golden = {};
const noticeText = () => `${byId('notice-title').textContent} ${byId('notice-message').textContent}`;
const noticeVisible = () => byId('notice').hidden === false;
function snapshot() {
  const exportHrefs = [...byId('export-links').innerHTML.matchAll(/href="([^"]+)"/g)].map(match => match[1].replaceAll('&amp;', '&'));
  const members = state.payload ? state.payload.analysis.members.map(member => member.tunnel_id) : [];
  const radius = byId('radius-plot').data || [];
  const heat = byId('similarity-plot').data || [];
  return {
    selector: byId('dataset-select').value,
    committed: state.payload ? state.payload.dataset.id : null,
    title: byId('dataset-title').textContent,
    members,
    selectedId: state.selectedId,
    tableRows: [...byId('metrics-body').innerHTML.matchAll(/data-tunnel-row="([^"]+)"/g)].map(match => match[1]).sort(),
    exportHrefs,
    tolerance: { ...state.tolerance },
    radiusIds: [...new Set(radius.map(trace => trace.legendgroup).filter(Boolean))].sort(),
    heatLabels: heat.length ? heat[0].x.length : 0,
    viewerDataset: state.viewer.datasetId,
    viewerMembers: state.viewer.sceneManifest.map(item => item.tunnelId).sort(),
    pcMember: state.physicochemistry.summary?.identity?.member_id ?? null,
  };
}
function problems(snap, expectGolden = true) {
  const out = [];
  const id = snap.committed;
  if (snap.selector !== id) out.push(`selector ${snap.selector} != committed ${id}`);
  if (JSON.stringify(snap.tableRows) !== JSON.stringify([...snap.members].sort())) out.push('metrics table rows differ from members');
  if (JSON.stringify(snap.radiusIds) !== JSON.stringify([...snap.members].sort())) out.push(`radius plot ${snap.radiusIds} != members`);
  if (snap.heatLabels !== snap.members.length) out.push('heatmap size differs from members');
  if (snap.viewerDataset !== id) out.push(`Mol* scene dataset ${snap.viewerDataset} != committed ${id}`);
  if (JSON.stringify(snap.viewerMembers) !== JSON.stringify([...snap.members].sort())) out.push('Mol* scene members differ');
  const encoded = encodeURIComponent(id);
  const wrong = snap.exportHrefs.filter(href => !href.startsWith(`/api/datasets/${encoded}/exports/`));
  if (wrong.length || !snap.exportHrefs.length) out.push(`export links not bound to ${id}: ${wrong.slice(0, 2)}`);
  if (snap.exportHrefs.some(href => !href.includes(`absolute_tolerance=${snap.tolerance.absolute}&relative_tolerance=${snap.tolerance.relative}`))) out.push('export tolerance differs from committed tolerance');
  if (expectGolden && golden[id] && snap.title !== golden[id].title) out.push(`title ${snap.title} != ${golden[id].title}`);
  return out;
}
function assertConsistent(id, label) {
  const snap = snapshot();
  assert.equal(snap.committed, id, `${label}: committed dataset`);
  assert.deepEqual(problems(snap), [], label);
  return snap;
}
async function loadClean(key) {
  assert.notEqual(await app.loadDataset(ids[key]), false, `clean load of ${key} must not be rejected`);
  await idle();
  return assertConsistent(ids[key], `clean ${key}`);
}
async function test(name, body) {
  hooks.beforeLoad = null; hooks.beforeSelect = null;
  net.gates.length = 0; net.failNext.length = 0;
  try { await body(); results.push({ name, status: 'PASS' }); console.log(`PASS ${name}`); }
  catch (error) { results.push({ name, status: 'FAIL', detail: error.stack }); console.error(`FAIL ${name}: ${error.message}`); await settle(); for (const g of net.gates) g.release(); await settle(); }
}
const inFlight = predicate => hold((url, method) => method === 'GET' && predicate(url));

// register the actual bundles through the real "Open prepared dataset" code path
for (const key of ['a', 'c1', 'c2', 'c3']) {
  assert.equal(await app.openPreparedDataset(`/bundles/${key}`), true);
  await idle();
}
// Golden snapshots come from quiet loads so the suite can also be pointed at a defective build.
for (const key of ['synthetic', 'a', 'c1', 'c2', 'c3']) {
  await app.loadDataset(ids[key]); await idle();
  golden[ids[key]] = snapshot();
}

// ------------------------------------------------------------------ tests
await test('15A-APP-01: Apply tolerance, then open another dataset before it finishes', async () => {
  await loadClean('a');
  const gate = inFlight(url => url.includes('absolute_tolerance=3'));
  byId('tol-absolute').value = '3'; byId('tol-relative').value = '0';
  const applying = byId('apply-tolerance').fire('click');
  await settle();
  assert.equal(state.loading, true);
  const postsBefore = net.posts.length;
  assert.equal(await app.openPreparedDataset('/bundles/c2'), false, 'concurrent open must be rejected, not silently dropped');
  assert.equal(net.posts.length, postsBefore, 'rejected open must not even contact the server');
  assert.equal(byId('dataset-select').value, ids.a, 'selector must keep naming the committed dataset');
  assert.equal(state.payload.dataset.id, ids.a);
  assert.ok(noticeVisible() && byId('notice').classes.has('error') && /in progress/i.test(noticeText()), noticeText());
  assert.match(byId('open-bundle-status').textContent, /in progress/i);
  assert.equal(await app.loadDataset(ids.c2), false);
  assert.equal(byId('dataset-select').value, ids.a);
  gate.release(); await applying; await idle();
  const snap = assertConsistent(ids.a, 'after tolerance commit');
  assert.deepEqual(snap.tolerance, { absolute: 3, relative: 0 });
  assert.ok(snap.exportHrefs.every(href => href.includes('absolute_tolerance=3')));
  assert.equal(byId('tol-absolute').value, '3');
});

await test('15A-APP-01: rapid dataset switching is serialized with visible rejection', async () => {
  await loadClean('a');
  const gate = inFlight(url => url.endsWith(`/api/datasets/${encodeURIComponent(ids.c2)}`));
  const first = app.loadDataset(ids.c2);
  await settle();
  const second = await app.loadDataset(ids.c1);
  const third = await app.loadDataset(ids.c3);
  assert.deepEqual([second, third], [false, false]);
  assert.equal(byId('dataset-select').value, ids.a);
  assert.equal(state.payload.dataset.id, ids.a);
  assert.ok(noticeVisible() && /in progress/i.test(noticeText()));
  gate.release();
  assert.equal(await first, true);
  await idle();
  assertConsistent(ids.c2, 'first accepted request wins');
  assert.equal(await app.loadDataset(ids.c1), true, 'a request after completion is accepted');
  await idle();
  assertConsistent(ids.c1, 'immediate follow-up');
  for (const key of ['c3', 'a', 'c2']) { assert.equal(await app.loadDataset(ids[key]), true); await idle(); assertConsistent(ids[key], `sequential ${key}`); }
});

await test('15A-APP-01: delayed physicochemistry response keeps the lock; late result lands in the right dataset', async () => {
  await loadClean('a');
  state.physicochemistry.summaryCache.clear(); state.physicochemistry.cache.clear(); // force real requests
  const gate = inFlight(url => url.includes('/physicochemistry/') && url.endsWith('/summary'));
  const loading = app.loadDataset(ids.c2);
  await settle(20);
  assert.equal(state.loading, true, 'load is still waiting for the delayed physicochemistry response');
  assert.equal(await app.loadDataset(ids.c1), false);
  assert.equal(state.payload.dataset.id, ids.c2, 'committed identity is c2 (payload committed), selector agrees');
  assert.equal(byId('dataset-select').value, ids.c2);
  gate.release(); assert.equal(await loading, true); await idle();
  const snap = assertConsistent(ids.c2, 'after delayed response');
  assert.equal(snap.pcMember, snap.selectedId);
});

await test('15A-APP-01: out-of-order physicochemistry responses never overwrite the newest selection', async () => {
  await loadClean('c2');
  state.physicochemistry.summaryCache.clear(); state.physicochemistry.cache.clear();
  const present = Object.keys(datasets[ids.c2].responses);
  assert.ok(present.length >= 2, 'c2 must carry at least two property-bearing members');
  const [m1, m2] = present;
  const g1 = inFlight(url => url.includes(`/physicochemistry/${encodeURIComponent(m1)}/summary`));
  const g2 = inFlight(url => url.includes(`/physicochemistry/${encodeURIComponent(m2)}/summary`));
  const s1 = app.selectTunnel(m1, 'test'); await settle();
  const s2 = app.selectTunnel(m2, 'test'); await settle();
  g2.release(); await settle(); g1.release();
  await Promise.all([s1, s2]); await settle(10);
  assert.equal(state.selectedId, m2);
  assert.equal(state.physicochemistry.summary.identity.member_id, m2, 'late m1 response must be discarded');
  assertConsistent(ids.c2, 'after out-of-order selections');
});

await test('15A-APP-01: stale selection continuation cannot touch a newer committed dataset', async () => {
  await loadClean('a');
  const staleMember = state.selectedId;
  let releaseSelect; const waiting = new Promise(resolve => { releaseSelect = resolve; });
  let armed = true;
  hooks.beforeSelect = id => { if (armed && id !== undefined) { armed = false; return waiting; } };
  const stale = app.selectTunnel(state.payload.analysis.members[1]?.tunnel_id || staleMember, 'stale click');
  await settle();
  hooks.beforeSelect = null;
  assert.equal(await app.loadDataset(ids.c2), true); await idle();
  const expectedSelected = state.selectedId;
  releaseSelect(); await stale; await settle(10);
  assert.equal(state.selectedId, expectedSelected);
  assert.equal(state.payload.dataset.id, ids.c2);
  assertConsistent(ids.c2, 'after stale continuation resolved');
});

await test('15A-APP-01: late background structure responses of an old dataset do not leak into the new one', async () => {
  const multi = ['synthetic', 'a', 'c1', 'c2', 'c3'].filter(key => fixture.datasets[key].payload.structures.length >= 2);
  assert.ok(multi.length >= 1, 'need a multi-structure dataset');
  const first = multi[0]; const second = multi.find(key => key !== first) || (first === 'c2' ? 'c1' : 'c2');
  await loadClean(second);
  const secondStructure = fixture.datasets[first].payload.structures[1].structure_id;
  const gate = inFlight(url => url.includes(`/api/datasets/${encodeURIComponent(ids[first])}/structures/${encodeURIComponent(secondStructure)}`));
  assert.equal(await app.loadDataset(ids[first]), true); await settle(10);
  assert.equal(gate.hits.length, 1, 'background structure fetch of the first dataset is pending');
  assert.equal(await app.loadDataset(ids[second]), true); await idle();
  const cacheKeys = [...state.structureCache.keys()];
  gate.release(); await settle(15);
  assert.equal(noticeVisible() && byId('notice').classes.has('error'), false, noticeText());
  assert.deepEqual([...state.structureCache.keys()], cacheKeys, 'late response must not change the new dataset cache');
  assertConsistent(ids[second], 'after late structure response');
});

await test('15A-APP-01: failed loads (404, network, identity mismatch, empty dataset) preserve the committed state', async () => {
  await loadClean('c2');
  const before = snapshot();
  const attempts = [
    ['unknown dataset (HTTP 404)', () => {}, 'definitely-not-a-dataset'],
    ['network failure', () => net.failNext.push({ predicate: url => url.includes(encodeURIComponent(ids.c1)), error: new TypeError('Failed to fetch') }), ids.c1],
  ];
  for (const [label, arm, target] of attempts) {
    arm();
    byId('dataset-select').value = target === ids.c1 ? ids.c1 : byId('dataset-select').value;
    assert.equal(await app.loadDataset(target), false, label);
    await idle();
    const snap = snapshot();
    assert.equal(snap.committed, ids.c2, label);
    assert.equal(snap.selector, ids.c2, `${label}: selector restored to committed dataset`);
    assert.deepEqual(snap, before, `${label}: nothing may change`);
    assert.ok(noticeVisible() && byId('notice').classes.has('error') && /Could not load dataset/.test(noticeText()), label);
  }
  // server answers with another dataset than requested
  const wrong = clone(datasets[ids.c1].payload);
  wrong.dataset.id = ids.c3;
  net.gates.length = 0;
  const original = datasets[ids.c1].payload; datasets[ids.c1].payload = wrong;
  try { assert.equal(await app.loadDataset(ids.c1), false); } finally { datasets[ids.c1].payload = original; }
  await idle(); assert.deepEqual(snapshot(), before, 'identity mismatch must not commit');
  // no tunnels
  const empty = clone(datasets[ids.c1].payload); empty.analysis.members = [];
  datasets[ids.c1].payload = empty;
  try { assert.equal(await app.loadDataset(ids.c1), false); } finally { datasets[ids.c1].payload = original; }
  await idle(); assert.deepEqual(snapshot(), before, 'empty dataset must not commit');
  assert.equal(await app.loadDataset(ids.c1), true, 'application recovers'); await idle();
  assertConsistent(ids.c1, 'recovered');
});

await test('15A-APP-01: failure after commit is reported precisely and identity stays consistent', async () => {
  await loadClean('a');
  hooks.beforeLoad = async () => { throw new Error('simulated Mol* failure'); };
  assert.equal(await app.loadDataset(ids.c2), false);
  hooks.beforeLoad = null; await idle();
  assert.equal(state.payload.dataset.id, ids.c2);
  assert.equal(byId('dataset-select').value, ids.c2, 'selector agrees with the committed dataset');
  assert.ok(noticeVisible() && /loaded with errors/i.test(noticeText()) && /3D scene/.test(noticeText()) && /Reload dataset/.test(noticeText()), noticeText());
  assert.ok(snapshot().exportHrefs.every(href => href.startsWith(`/api/datasets/${encodeURIComponent(ids.c2)}/exports/`)));
  assert.equal(byId('load-dataset').textContent, 'Reload dataset');
  assert.equal(await app.loadDataset(ids.c2), true); await idle();
  assertConsistent(ids.c2, 'reload repairs the scene');
});

await test('15A-APP-01: exports never silently refer to another dataset or tolerance', async () => {
  await loadClean('a');
  const link = { dataset: { datasetId: ids.a, absolute: String(state.tolerance.absolute), relative: String(state.tolerance.relative) } };
  const click = target => { const event = { target: { closest: () => target }, prevented: false, preventDefault() { this.prevented = true; } }; return byId('export-links').fire('click', event).then(() => event); };
  assert.equal((await click(link)).prevented, false, 'matching idle export is allowed');
  assert.equal((await click({ dataset: { ...link.dataset, datasetId: ids.c2 } })).prevented, true, 'link for another dataset is blocked');
  assert.match(noticeText(), /Export blocked/);
  assert.equal((await click({ dataset: { ...link.dataset, absolute: '9' } })).prevented, true, 'link with another tolerance is blocked');
  const gate = inFlight(url => url.includes('absolute_tolerance=3'));
  byId('tol-absolute').value = '3';
  const applying = byId('apply-tolerance').fire('click'); await settle();
  assert.equal((await click(link)).prevented, true, 'exports are blocked while a dataset operation is running');
  gate.release(); await applying; await idle();
  const snap = assertConsistent(ids.a, 'after tolerance');
  assert.ok(snap.exportHrefs.every(href => href.includes('absolute_tolerance=3')));
  // every generated link carries the identity it was built for
  assert.ok([...byId('export-links').innerHTML.matchAll(/data-dataset-id="([^"]+)"/g)].every(match => match[1] === ids.a));
  await loadClean('c2');
  await state.physicochemistry.selectTunnel(state.selectedId);
  const pcLinks = [...byId('pc-export-links').innerHTML.matchAll(/data-dataset-id="([^"]+)"/g)];
  assert.ok(pcLinks.length > 0 && pcLinks.every(match => match[1] === ids.c2), 'physicochemistry exports carry dataset identity');
});

await test('15A-APP-01: property-bearing -> missing -> no-property -> property-bearing transitions through real loads', async () => {
  await loadClean('c2');
  const c2Present = state.payload.analysis.members.map(m => m.tunnel_id).find(id => datasets[ids.c2].responses[id]);
  await app.selectTunnel(c2Present, 'test'); await settle(10);
  assert.equal(state.physicochemistry.summary.identity.member_id, c2Present);
  await loadClean('c3');
  const members = state.payload.analysis.members.map(m => m.tunnel_id);
  const missing = members.filter(id => !datasets[ids.c3].responses[id]);
  const present = members.filter(id => datasets[ids.c3].responses[id]);
  assert.ok(missing.length && present.length, 'c3 must mix missing and property-bearing members');
  await app.selectTunnel(present[0], 'test'); await settle(10);
  assert.equal(state.physicochemistry.summary.identity.member_id, present[0]);
  await app.selectTunnel(missing[0], 'test'); await settle(10);
  assert.equal(state.physicochemistry.summary, null);
  assert.match(byId('pc-member-title').textContent, /unavailable/i);
  assert.match(byId('pc-charge-note').textContent, /not zero/i);
  await loadClean('c1');
  assert.equal(state.physicochemistry.summary, null);
  assert.equal(byId('pc-empty').hidden, false);
  assert.equal(byId('pc-content').hidden, true);
  await loadClean('c2');
  assert.equal(state.physicochemistry.summary.identity.member_id, state.selectedId);
  assert.equal(byId('pc-empty').hidden, true);
  assert.equal(snapshot().pcMember, state.selectedId);
});

await test('15A-APP-01: load button names a pending selector choice instead of implying it is loaded', async () => {
  await loadClean('a');
  assert.equal(byId('load-dataset').textContent, 'Reload dataset');
  byId('dataset-select').value = ids.c2;
  await byId('dataset-select').fire('change');
  assert.equal(byId('load-dataset').textContent, 'Load selected dataset');
  assert.equal(state.payload.dataset.id, ids.a, 'choosing in the selector alone never changes the committed dataset');
  await byId('load-dataset').fire('click'); await idle();
  assertConsistent(ids.c2, 'after pressing Load');
  assert.equal(byId('load-dataset').textContent, 'Reload dataset');
});


// ====================================================================================================
// Task 14A-V: post-commit failure reporting and explicit degraded state (deterministic fault injection)
// ====================================================================================================
const statusText = () => byId('open-bundle-status').textContent;
const plotsCleared = () => byId('radius-plot').data == null && byId('similarity-plot').data == null
  && /unavailable|failed/i.test(byId('radius-plot').innerHTML) && /unavailable|failed/i.test(byId('similarity-plot').innerHTML);
const failPlotlyOnce = () => {
  const original = globalThis.window.Plotly.react; let armed = true;
  globalThis.window.Plotly.react = async (...args) => { if (armed) { armed = false; throw new Error('simulated Plotly failure'); } return original(...args); };
  return () => { globalThis.window.Plotly.react = original; };
};
function exportsBoundTo(id) {
  const hrefs = snapshot().exportHrefs;
  return hrefs.length > 0 && hrefs.every(href => href.startsWith(`/api/datasets/${encodeURIComponent(id)}/exports/`));
}

await test('14A-V-01: open prepared dataset, failure AFTER commit -> message states the new dataset is active', async () => {
  await loadClean('a');
  hooks.beforeLoad = async () => { throw new Error('simulated Mol* failure'); };
  assert.equal(await app.openPreparedDataset('/bundles/c2'), false);
  hooks.beforeLoad = null; await idle();
  // identity: the new dataset IS committed everywhere that carries identity
  assert.equal(state.payload.dataset.id, ids.c2);
  assert.equal(byId('dataset-select').value, ids.c2, 'selector shows the committed dataset');
  assert.ok(exportsBoundTo(ids.c2), 'exports are bound to the committed dataset');
  assert.deepEqual(snapshot().tableRows, snapshot().members.slice().sort(), 'table belongs to the committed dataset');
  // the message must describe that state and must not claim the previous dataset is unchanged
  assert.match(statusText(), /now the active dataset/);
  assert.doesNotMatch(statusText(), /previous\w* (displayed )?dataset .*unchanged/i);
  assert.ok(statusText().includes(ids.c2) && /3D scene/.test(statusText()), statusText());
  assert.match(noticeText(), /loaded with errors/i);
  // every view that did not finish is cleared and labelled; nothing from dataset A remains visible
  assert.equal(state.degraded?.stage, '3D scene');
  assert.equal(byId('workspace').attributes['data-degraded-stage'], '3D scene');
  assert.equal(byId('viewer-unavailable').hidden, false, '3D scene is marked unavailable');
  assert.notEqual(state.viewer.datasetId, ids.a, 'previous dataset scene is gone');
  assert.equal(state.viewer.datasetId, null);
  assert.ok(plotsCleared(), 'plots are cleared, not left showing the previous dataset');
  assert.match(byId('pc-member-title').textContent, /unavailable/i);
  // reload repairs everything and removes the degraded marker
  assert.equal(await app.loadDataset(ids.c2), true); await idle();
  assert.equal(state.degraded, null);
  assert.equal(byId('viewer-unavailable').hidden, true);
  assert.equal(byId('workspace').attributes['data-degraded-stage'], undefined);
  assertConsistent(ids.c2, 'reload after degraded state');
});

await test('14A-V-02: open prepared dataset, failure BEFORE commit -> previous dataset truthfully reported unchanged', async () => {
  await loadClean('a');
  const before = snapshot();
  net.failNext.push({ predicate: (url, method) => method === 'GET' && url.includes(encodeURIComponent(ids.c1)) && !url.includes('/physicochemistry/'), error: new TypeError('Failed to fetch') });
  assert.equal(await app.openPreparedDataset('/bundles/c1'), false); await idle();
  assert.equal(state.lastOutcome.committed, false);
  assert.match(statusText(), new RegExp(`previously displayed dataset "${ids.a}" is unchanged`));
  assert.doesNotMatch(statusText(), /now the active dataset/);
  assert.deepEqual(snapshot(), before, 'no state changed');
  assert.equal(state.degraded, null);
  assert.match(noticeText(), /Could not load dataset/);
});

await test('14A-V-03: failure during plot rendering after commit clears the plots (no previous-dataset chart) and is reported', async () => {
  await loadClean('a');
  const restore = failPlotlyOnce();
  try { assert.equal(await app.loadDataset(ids.c1), false); } finally { restore(); }
  await idle();
  assert.equal(state.lastOutcome.committed, true); assert.equal(state.lastOutcome.stage, 'plots');
  assert.equal(state.payload.dataset.id, ids.c1); assert.equal(byId('dataset-select').value, ids.c1);
  assert.ok(exportsBoundTo(ids.c1));
  assert.ok(plotsCleared(), `plots must not show dataset A: ${byId('radius-plot').innerHTML}`);
  assert.equal(state.viewer.datasetId, ids.c1, 'the 3D scene finished and belongs to the committed dataset');
  assert.equal(byId('viewer-unavailable').hidden, true);
  assert.match(noticeText(), /loaded with errors/i); assert.match(noticeText(), /plots/);
  assert.match(byId('pc-member-title').textContent, /unavailable/i, 'the not-yet-run physicochemistry stage is not left implying a result');
  assert.equal(await app.loadDataset(ids.c1), true); await idle();
  assert.equal(state.degraded, null); assertConsistent(ids.c1, 'plots recovered');
});

await test('14A-V-04: failure during physicochemistry update after commit is reported; geometry views stay valid', async () => {
  await loadClean('a');
  state.physicochemistry.cache.clear(); state.physicochemistry.summaryCache.clear();
  net.failNext.push({ predicate: (url, method) => method === 'GET' && url.includes('/physicochemistry/') && url.includes(encodeURIComponent(ids.c2)), error: new TypeError('Failed to fetch') });
  assert.equal(await app.loadDataset(ids.c2), false); await idle();
  assert.equal(state.lastOutcome.committed, true); assert.equal(state.lastOutcome.stage, 'physicochemistry panel');
  assert.equal(state.payload.dataset.id, ids.c2); assert.equal(byId('dataset-select').value, ids.c2);
  assert.match(byId('pc-member-title').textContent, /unavailable/i);
  assert.match(byId('pc-summary-namespaces').innerHTML, /not zero/i, 'missing is not rendered as zero');
  assert.equal(state.viewer.datasetId, ids.c2, 'scene unaffected');
  assert.deepEqual(snapshot().radiusIds, snapshot().members.slice().sort(), 'plots unaffected and belong to the committed dataset');
  assert.match(noticeText(), /physicochemistry panel/);
  state.physicochemistry.cache.clear(); state.physicochemistry.summaryCache.clear();
  assert.equal(await app.loadDataset(ids.c2), true); await idle();
  assertConsistent(ids.c2, 'physicochemistry recovered');
});

await test('14A-V-05: tolerance failure after commit keeps exports, inputs and committed tolerance coherent', async () => {
  await loadClean('a');
  byId('tol-absolute').value = '3'; byId('tol-relative').value = '0';
  hooks.beforeLoad = async () => { throw new Error('simulated Mol* failure'); };
  await byId('apply-tolerance').fire('click'); await idle();
  hooks.beforeLoad = null;
  assert.equal(state.tolerance.absolute, 3, 'tolerance was committed with the payload');
  assert.equal(byId('tol-absolute').value, '3');
  assert.ok(snapshot().exportHrefs.every(href => href.includes('absolute_tolerance=3&relative_tolerance=0')), 'exports carry the committed tolerance');
  assert.equal(state.degraded?.stage, '3D scene'); assert.ok(plotsCleared());
  // an export link for the previous tolerance is refused
  const stale = { dataset: { datasetId: ids.a, absolute: '2', relative: '0' } };
  const event = { target: { closest: () => stale }, prevented: false, preventDefault() { this.prevented = true; } };
  await byId('export-links').fire('click', event);
  assert.equal(event.prevented, true, 'export with the old tolerance identity is blocked');
  assert.equal(await app.loadDataset(ids.a, { tolerance: { absolute: 2, relative: 0 }, keepSelection: true, preserveFilters: true }), true); await idle();
  assertConsistent(ids.a, 'tolerance restored');
});

await test('14A-V-06: tolerance failure BEFORE commit restores the inputs to the active tolerance', async () => {
  await loadClean('a');
  const before = snapshot();
  byId('tol-absolute').value = '3'; byId('tol-relative').value = '0.5';
  net.failNext.push({ predicate: (url, method) => method === 'GET' && url.includes('absolute_tolerance=3'), error: new TypeError('Failed to fetch') });
  await byId('apply-tolerance').fire('click'); await idle();
  assert.equal(byId('tol-absolute').value, String(before.tolerance.absolute), 'rejected value is not left in the input');
  assert.equal(byId('tol-relative').value, String(before.tolerance.relative));
  assert.deepEqual(snapshot(), before);
  assert.match(noticeText(), /previously displayed dataset .* is unchanged/);
  assert.equal(state.degraded, null);
});

await test('14A-V-07: a rejected concurrent request neither alters the degraded marker nor claims a dataset change', async () => {
  await loadClean('a');
  hooks.beforeLoad = async () => { throw new Error('simulated Mol* failure'); };
  assert.equal(await app.loadDataset(ids.c2), false);
  hooks.beforeLoad = null; await idle();
  const degraded = JSON.stringify(state.degraded);
  const gate = inFlight(url => url.includes(encodeURIComponent(ids.c3)));
  const running = app.loadDataset(ids.c3); await settle();
  assert.equal(await app.loadDataset(ids.c1), false, 'concurrent request rejected');
  assert.match(noticeText(), /Another operation is in progress/);
  assert.equal(byId('dataset-select').value, ids.c2, 'selector stays on the committed dataset while another load runs');
  assert.equal(JSON.stringify(state.degraded), degraded, 'degraded marker untouched by a rejected request');
  gate.release(); assert.equal(await running, true); await idle();
  assert.equal(state.degraded, null, 'a successful commit clears the degraded marker');
  assertConsistent(ids.c3, 'after concurrent rejection and successful load');
});

const summary = {
  status: results.every(result => result.status === 'PASS') ? 'PASS' : 'FAIL',
  static_dir: staticDir,
  pass: results.filter(result => result.status === 'PASS').length,
  fail: results.filter(result => result.status === 'FAIL').length,
  results,
};
fs.writeFileSync(outputPath, JSON.stringify(summary, null, 2) + '\n');
if (summary.fail) process.exitCode = 1;
process.exit(process.exitCode || 0);
