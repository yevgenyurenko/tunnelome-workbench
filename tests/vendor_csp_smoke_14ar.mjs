import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import crypto from 'node:crypto';

const output = process.argv[2];
const root = new URL('../tunnelome_gui/static/vendor/', import.meta.url);
const results = [];

function sandbox() {
  const style = () => ({ setProperty() {}, removeProperty() {}, getPropertyValue: () => '' });
  const element = () => ({
    style: style(), childNodes: [], sheet: { insertRule() {}, addRule() {}, deleteRule() {}, cssRules: [] },
    setAttribute() {}, getAttribute: () => null, removeAttribute() {},
    appendChild: child => child, removeChild: child => child, insertBefore: child => child,
    addEventListener() {}, removeEventListener() {},
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
    getContext: () => null, querySelector: () => null, querySelectorAll: () => [],
  });
  const document = {
    baseURI: 'http://127.0.0.1/', documentElement: element(),
    head: element(), body: element(),
    createElement: element, createElementNS: element,
    createTextNode: text => ({ nodeType: 3, textContent: text }),
    getElementsByTagName: () => [], getElementById: () => null,
    querySelector: selector => selector === 'head' ? document.head : (selector === 'body' ? document.body : null),
    querySelectorAll: () => [],
    addEventListener() {}, removeEventListener() {},
  };
  const value = {
    console, setTimeout, clearTimeout, setInterval, clearInterval, setImmediate, clearImmediate,
    Buffer, URL, URLSearchParams, Blob,
    DOMParser: class { parseFromString() { return document; } },
    XMLSerializer: class { serializeToString() { return '<svg/>'; } },
    TextEncoder, TextDecoder, Uint8Array, Uint8ClampedArray, Uint16Array, Uint32Array,
    Int8Array, Int16Array, Int32Array, Float32Array, Float64Array, ArrayBuffer, DataView,
    performance: { now: () => Date.now() }, navigator: { userAgent: 'node', language: 'en-US' },
    location: { href: 'http://127.0.0.1/' }, document, devicePixelRatio: 1,
    requestAnimationFrame: callback => setTimeout(callback, 0), cancelAnimationFrame: clearTimeout,
    getComputedStyle: () => ({ getPropertyValue: () => '', fontStretch: '' }),
    addEventListener() {}, removeEventListener() {},
  };
  value.self = value; value.window = value; value.globalThis = value;
  return vm.createContext(value, { codeGeneration: { strings: false, wasm: true } });
}

for (const [name, relative, exportName] of [
  ['Mol*', 'molstar/molstar.js', 'molstar'],
  ['Plotly', 'plotly/plotly.min.js', 'Plotly'],
]) {
  const context = sandbox();
  const source = fs.readFileSync(new URL(relative, root), 'utf8');
  assert.equal(source.includes('new Function'), false, `${name} still contains new Function`);
  assert.equal(/(^|[^\w$.])Function\s*\(/.test(source), false, `${name} still contains Function(...) eval-form code generation`);
  assert.throws(() => new vm.Script('new Function("return 1")').runInContext(context), /EvalError/);
  new vm.Script(source, { filename: relative }).runInContext(context, { timeout: 30000 });
  assert.ok(context[exportName], `${name} did not expose ${exportName}`);
  if (name === 'Mol*') assert.equal(typeof context.molstar.Viewer.create, 'function');
  results.push({
    name, status: 'PASS', code_generation_strings: false, pinned_wasm_allowed: true,
    static_new_function_absent: true, static_eval_form_function_absent: true,
    sha256: crypto.createHash('sha256').update(source).digest('hex'),
    export_present: true,
  });
  console.log(`PASS ${name} evaluates with string code generation disabled and pinned WASM allowed`);
}
const evidence = { status: 'PASS', scope: 'Node vm initialization only; not Chromium, Mol* scene, Plotly rendering or WebGL acceptance', results };
if (output) fs.writeFileSync(output, JSON.stringify(evidence, null, 2) + '\n');
