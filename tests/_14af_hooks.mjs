export async function resolve(specifier, context, nextResolve) {
  if (specifier === './viewer.js' && /\/app\.js$/.test(context.parentURL || '')) {
    return { url: new URL('./_14af_viewer_stub.mjs', import.meta.url).href, shortCircuit: true };
  }
  return nextResolve(specifier, context);
}
