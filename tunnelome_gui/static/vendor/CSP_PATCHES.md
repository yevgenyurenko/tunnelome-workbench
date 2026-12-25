# CSP compatibility patches to vendored browser dependencies

The vendored `molstar.js` and `plotly.min.js` distributions are patched so they run
under the shipped strict Content-Security-Policy
(`script-src 'self' 'wasm-unsafe-eval'`) without enabling JavaScript
`'unsafe-eval'` and without `'unsafe-inline'` for scripts.

The web application loads both libraries as classic scripts; `index.html` contains
no inline script bodies and the application modules contain no `eval`/`new Function`.

## Provenance

| Component | Upstream version | Upstream source | Original SHA256 | Patched SHA256 |
|---|---|---|---|---|
| Mol* (`molstar`) | 4.18.0 | `molstar@4.18.0/build/viewer/molstar.js` | `0dba8aea4c75a6816bdf900ba52e379e103715e9efe4e533cd9e8d304110a27d` | `481b47968d5cfdb774127db4a1be5de61a3a4e06777adf9a2cdc5ae4e99c6916` |
| Plotly.js (`plotly.js-dist-min`) | 2.35.3 | `plotly.js-dist-min@2.35.3/plotly.min.js` | `fc84e3cfa55d23d3654c562ea5deb3c274eb6972a6adf66941d1a821e34825e4` | `0d9d1209e4ef68b603f7b036e42dbe15fe4b19f9512db7c875292fb931b2ed9b` |

Licences are unchanged (`molstar/LICENSE`, `plotly/LICENSE`). No scientific or
numeric logic is modified: every edit replaces runtime string-to-code generation
with semantically equivalent static syntax or closures.

## Mol* patches

1. `Ze` (`createNamedFunction`): the upstream `new Function("body", ...)` named
   wrapper is replaced with a closure plus `Object.defineProperty(name)`. The
   callback binding via `apply(this, arguments)` is preserved; only the wrapper's
   own strict-mode coercion differs, which is irrelevant to callers.
2. `bt` (`dynCall` wrapper): the upstream `new Function("dynCall","rawFunction", ...)`
   factory is replaced by a rest-argument closure that calls
   `t["dynCall_" + signature](pointer, ...arguments)`. Same dispatch semantics.
3. `A.g` (global object): removed the `new Function("return this")()` fallback;
   `globalThis`/`this`/`window` remain as upstream fallbacks.
4. Embedded `setImmediate`: non-function callbacks now raise `TypeError` instead of
   compiling a string with `new Function`. Standard `setImmediate` only accepts
   functions.
5. Trigger description templating: replaced `new Function(...names, "return \`...\`")`
   with regex substitution of `${identifier}` placeholders. All Mol* trigger
   descriptions use simple identifiers (e.g. `${triggers}`), so the result is
   identical for every shipped description.
6. **Emscripten embind (`_embind_register_class_function`)**: the inline `new_`
   helper compiled a wrapper with `var t=Function; ... t.apply(...)`. This ran
   during WASM/embind registration (Mol* startup) and is the actual CSP startup
   blocker. It is replaced with an equivalent closure factory that preserves the
   argument-count check, `toWireType`/`fromWireType` conversions, `invoker` call,
   destructor handling (both `destructors` array and per-argument `.O` paths), and
   the wrapper `name`/`length`. `_embind_register_class_function` is the only
   code-generation site reached during Mol* WASM initialization.

7. **Emscripten WASM loader (`data:` URI fetch, Task 14A-F)**: the module's
   `instantiateArrayBuffer` helper `n(e)` fetched the WASM URL unless it was a
   `file://` URL. Mol* embeds its WebAssembly as a `data:application/octet-stream;base64,…`
   URI, so under `connect-src 'self'` that `fetch` was blocked, logged two console
   errors at every startup (Chrome: `Connecting to 'data:…' violates … connect-src` and
   `Fetch API cannot load data:…`) and only then fell back to the in-memory decoder.
   The condition now also skips the network path when the URL is a `data:` URI
   (`||ue(he,Be)`, the same predicate the streaming-instantiation branch already used),
   so the embedded bytes are decoded directly. The CSP is unchanged (`connect-src 'self'`
   is not widened); no behaviour changes other than the removed failing request.

## Plotly patches

1. Global object fallback: removed both `new Function("return this")()` fallbacks;
   `globalThis`/`this`/`window` remain.
2. `function-bind` polyfill (module `31917`): replaced `Function("binder", ...)` with
   an equivalent closure and `Object.defineProperty(length)`. This polyfill is only
   used when native `Function.prototype.bind` is missing (dead code in modern browsers).
3. `is-generator-function` probe (module `80340`): replaced the lazy
   `Function("return function*() {}")()` feature probe with a static generator
   literal. Plotly's bundle already requires ES2015+ syntax (`class`, `const`,
   arrow functions, spread), so generator syntax introduces no new parser floor.

## Residual latent code-generation sites (not startup / not used by this app)

These were reviewed and deliberately left unchanged because they are lazy,
guarded, and/or belong to unused subsystems; rewriting general-purpose
dependencies was judged out of scope and higher risk:

- `get-intrinsic` (module `71129`): its async/generator constructor probe
  (`h=Function; ... h('"use strict"; return (' + t + ').constructor;')()`) is only
  invoked when resolving `%AsyncFunction%` / `%GeneratorFunction%` /
  `%AsyncGeneratorFunction%` intrinsics, and is wrapped in `try/catch`. Normal
  Plotly SVG plotting does not request those intrinsics.
- `regl` (WebGL command compiler): `Function.apply(null, ...)` is only reached when
  compiling regl command functions for WebGL trace types (`scattergl`, `heatmapgl`,
  `splom`, `parcoords`, etc.). This application uses only SVG trace types
  (`scatter`, `heatmap`, `line`, `rect`), so regl code generation is not triggered.
- `Function.prototype.apply/call/bind` and `Function.prototype[Symbol.hasInstance]`
  references are ordinary method/property uses, not code generation.

## Verification

- Static: both files contain zero `new Function`, zero bare `Function(` call form,
  and zero `Function`-as-value construction sites reachable at startup.
- Dynamic: `tests/vendor_csp_smoke_14ar.mjs` evaluates both libraries in a Node
  `vm` context with `codeGeneration.strings = false` and `wasm = true`. Mol*,
  including its asynchronous WASM/embind initialization, and Plotly initialize
  without an `EvalError` (3/3 deterministic runs). This is **not** a substitute
  for real-browser/WebGL acceptance, which remains gated separately.
