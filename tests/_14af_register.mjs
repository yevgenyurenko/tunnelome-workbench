// Loader registration for the 14A-F dataset-concurrency tests: replaces ONLY viewer.js (Mol*) by a stub.
import { register } from 'node:module';
register('./_14af_hooks.mjs', import.meta.url);
