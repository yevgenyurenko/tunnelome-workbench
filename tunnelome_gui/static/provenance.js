import { escapeHtml, identity, shortName } from './geometry.js';

const dialog = document.getElementById('info-dialog');
const content = document.getElementById('dialog-content');

function openDialog(title, eyebrow, html) {
  document.getElementById('dialog-title').textContent = title;
  document.getElementById('dialog-eyebrow').textContent = eyebrow;
  content.innerHTML = html;
  dialog.showModal();
}

export function showProvenance(member, analysis, structure, annotation = {}, bundle = null) {
  const provenance = member.provenance;
  const files = Object.entries(provenance.sources).map(([kind, source]) => `<tr><td>${escapeHtml(kind.replaceAll('_', ' '))}</td><td>${escapeHtml(source.path)}</td><td><code>${escapeHtml(source.sha256)}</code></td></tr>`).join('');
  const warnings = member.qc.warnings.length
    ? `<ul>${member.qc.warnings.map(warning => `<li>${escapeHtml(JSON.stringify(warning))}</li>`).join('')}</ul>`
    : '<p>No member QC warnings. Ensemble and cross-member statuses remain visible in the dataset summary.</p>';
  const item = identity(member);
  const labelEntries = Array.isArray(annotation.classification_labels) ? annotation.classification_labels : [];
  const labelsHtml = labelEntries.length
    ? `<table class="provenance-files"><thead><tr><th>Label</th><th>Meaning</th><th>Scheme / verification</th><th>Pinned source + SHA256</th></tr></thead><tbody>${labelEntries.map(label => `<tr><td><strong>${escapeHtml(label.label)}</strong></td><td>${escapeHtml(label.meaning || '— (no meaning supplied)')}</td><td>${escapeHtml(label.scheme || '')}<br>${escapeHtml(label.verification || '')}</td><td>${escapeHtml(label.source?.path || '')}<br><code>${escapeHtml(label.source?.sha256 || '')}</code></td></tr>`).join('')}</tbody></table><p class="muted small">External classification labels are attested annotations from SHA256-pinned sources; they are not independently verified and are not interpreted as biological tunnel equivalence.</p>`
    : '<p>No external classification label is recorded for this tunnel.</p>';
  const moleChain = annotation.mole_structure_chain_id;
  const moleChainHtml = moleChain
    ? `<h3>Declared MOLE subset chain</h3><p><strong>${escapeHtml(moleChain)}</strong> — declared <code>mole_structure_chain_id</code> (domain chain <strong>${escapeHtml(annotation.domain_chain_id || item.chain)}</strong>). The strict importer verifies that the domain rigid transform R·p+t covers all atoms of this declared subset chain against the aligned structure (serial-independent atom identity, exact identity-set equality); missing or inconsistent aligned-chain evidence rejects the member.</p>`
    : '';
  const structureFormat = String(structure.format || 'pdb').toUpperCase();
  const bundleHtml = bundle
    ? `<h3>Dataset bundle</h3><dl><dt>Bundle ID</dt><dd>${escapeHtml(bundle.bundle_id || '—')}</dd><dt>Manifest SHA256</dt><dd><code>${escapeHtml(bundle.manifest_sha256 || '')}</code></dd><dt>Bundle files</dt><dd>${escapeHtml(String(bundle.file_count ?? '—'))} SHA256-pinned relative-path files</dd></dl>`
    : '';
  openDialog(shortName(member), 'SCIENTIFIC PROVENANCE', `
    <h3>Identity & coordinate frame</h3><dl>
      <dt>Structure (PDB)</dt><dd>${escapeHtml(item.structure)}</dd>
      <dt>Chain</dt><dd>${escapeHtml(item.chain)}</dd>
      <dt>Domain</dt><dd>${escapeHtml(item.domain)}</dd>
      <dt>Tunnel</dt><dd>${escapeHtml(item.tunnel)} · <code>${escapeHtml(item.tunnelId)}</code></dd>
      <dt>Structure ID</dt><dd>${escapeHtml(structure.structure_id)} · deduplicated aligned representation (${escapeHtml(structureFormat)})</dd>
      <dt>Independent unit</dt><dd>${escapeHtml(member.independent_unit_id)}</dd>
      <dt>Aligned frame</dt><dd>${escapeHtml(provenance.aligned_profile_frame.name)} (reference)</dd>
      <dt>Alignment reference</dt><dd><code>${escapeHtml(analysis.alignment_reference.reference_id)}</code></dd>
      <dt>Aligned structure</dt><dd>${escapeHtml(structure.relative_path)}<br>SHA256 verified: <code>${escapeHtml(structure.sha256)}</code></dd>
      <dt>Transform</dt><dd>${escapeHtml(provenance.transform.transform_id)} · ${escapeHtml(provenance.transform.direction)}</dd>
    </dl>
    <h3>Association & QC</h3><dl><dt>Status</dt><dd>${escapeHtml(member.association_status)}</dd><dt>Independently verified</dt><dd>${member.independently_verified}</dd><dt>Member / ensemble QC</dt><dd>${escapeHtml(member.qc.status)} / ${escapeHtml(analysis.qc.status)}</dd></dl>${warnings}
    <h3>Classification labels</h3>${labelsHtml}
    ${moleChainHtml}
    ${bundleHtml}
    <h3>Source records</h3><table class="provenance-files"><thead><tr><th>Role</th><th>Relative path</th><th>SHA256</th></tr></thead><tbody>${files}</tbody></table>
    <h3>Units & scope</h3><p>Aligned coordinates, geometric arc length, centerline length and Hausdorff distances are Cartesian ångströms. Stored MOLE distances, omit-start and radii are unverified source units. No unit conversion, profile resampling or scientific recalculation is performed by the GUI.</p>
    <p class="scope-warning">Vertex-based geometric similarity is not biological equivalence. Radius, direction, path length, multiplicity and biological function are not inferred.</p>`);
}

export function showPhysicochemistryProvenance(summary) {
  const provenance = summary.provenance;
  const sourceRows = [summary.primary_source, ...summary.crosscheck_sources].map(source => `<tr>
    <td>${escapeHtml(source.role || 'primary')}</td><td>${escapeHtml(source.path)}</td>
    <td><code>${escapeHtml(source.sha256)}</code></td><td>${escapeHtml(String(source.size_bytes ?? '—'))}</td></tr>`).join('');
  const missing = summary.availability.filter(item => item.status !== 'available');
  const scalar = summary.scalar_fields[0];
  openDialog('Original physicochemistry', 'SOURCE PROVENANCE & ELIGIBILITY', `
    <h3>Stable identity</h3><dl>
      <dt>Member</dt><dd><code>${escapeHtml(summary.identity.member_id)}</code></dd>
      <dt>Structure / chain / domain / tunnel</dt><dd>${escapeHtml(summary.identity.pdb_id)} · ${escapeHtml(summary.identity.chain_id)} · ${escapeHtml(summary.identity.domain_id)} · ${escapeHtml(summary.identity.tunnel_id)}</dd>
      <dt>Content key</dt><dd><code>${escapeHtml(summary.content_key)}</code></dd>
      <dt>Parser</dt><dd>${escapeHtml(summary.parser.name)} ${escapeHtml(summary.parser.version)}</dd>
      <dt>MOLE / semantics</dt><dd>${escapeHtml(summary.source_semantics.mole_version)} · ${escapeHtml(summary.source_semantics.property_semantics_version)}<br><code>${escapeHtml(summary.source_semantics.semantics_reference)}</code></dd>
      <dt>Source selector</dt><dd><code>${escapeHtml(summary.source_semantics.source_selector)}</code> · index ${summary.source_semantics.tunnel_source_index}</dd>
      <dt>Chemicalize predictor</dt><dd>${escapeHtml(String(summary.source_semantics.chemicalize_predictor_version))} · ${escapeHtml(summary.source_semantics.chemicalize_predictor_missing_reason)}</dd>
    </dl>
    <h3>Independent eligibility axes</h3><dl>
      <dt>Original source analysis</dt><dd>${summary.eligibility.source_analysis.eligible ? 'eligible' : 'not eligible'} · ${escapeHtml(summary.eligibility.source_analysis.basis)}</dd>
      <dt>Aligned geometry</dt><dd>${summary.eligibility.aligned_geometry.accepted_in_this_dataset ? 'accepted' : 'rejected'} · ${escapeHtml(summary.eligibility.aligned_geometry.status)}</dd>
      <dt>Representative manifest</dt><dd>${escapeHtml(provenance.representative_manifest.membership)} · run evidence ${escapeHtml(provenance.representative_manifest.run_evidence_membership)}</dd>
      <dt>Source integrity</dt><dd>${escapeHtml(provenance.source_integrity.status)} · inventory ${escapeHtml(provenance.source_integrity.source_inventory_membership)}</dd>
      <dt>Geometric association</dt><dd>profile/PDB ${escapeHtml(provenance.geometric_association.profile_pdb_check.status)} · run ${escapeHtml(provenance.geometric_association.run_evidence_association.status)}</dd>
      <dt>Full-run scope</dt><dd>${escapeHtml(provenance.run_provenance.scope)}</dd>
    </dl><p class="scope-warning">${escapeHtml(summary.eligibility.note)} A geometry rejection does not convert verified original values to missing or zero.</p>
    <h3>Separate property namespaces</h3>${Object.values(summary.namespaces).map(block => `<p><strong>${escapeHtml(block.label)}</strong><br>${escapeHtml(block.description)}</p>`).join('')}
    <p>Every displayed number retains its raw source lexeme, semantic unit ID, source-lexeme decimal precision and missing reason. MOLE source distances use <code>_source_units</code>; Cartesian geometric arc lengths are ångströms and never control layer ownership.</p>
    <h3>Availability & point Charge</h3><p>${missing.map(item => `${escapeHtml(item.level)}.${escapeHtml(item.property)}: ${escapeHtml(item.status)} / ${escapeHtml(item.reason)}`).join('<br>') || 'All reviewed summary and layer values are available.'}</p>
    <p><strong>Point Charge:</strong> analytical encoding ${escapeHtml(scalar.analytical_series.encoding)} · reason ${escapeHtml(scalar.analytical_series.missing_reason)} · display allowed ${scalar.display_allowed}. Raw series is provenance-only. Summary and layer Charge remain valid source-table values.</p>
    <h3>Configuration projection</h3><p>Missing reason: ${escapeHtml(String(summary.config_missing_reason))}. Portable omissions: ${escapeHtml(summary.config_projection_omissions.join(', ') || 'none')}.</p><details><summary>Show portable source Config</summary><pre>${escapeHtml(JSON.stringify(summary.config, null, 2))}</pre></details>
    <h3>Pinned sources</h3><table class="provenance-files"><thead><tr><th>Role</th><th>Portable name</th><th>SHA256</th><th>Bytes</th></tr></thead><tbody>${sourceRows}</tbody></table>
    <h3>Scope</h3><p>No unit conversion, missing-value interpolation, aligned comparative property statistics, electrostatic-potential derivation, biological inference or new MOLE calculation is performed.</p>`);
}

export function showScalarProvenance(raw) {
  const rows = raw.points.slice(0, 100).map(point => `<tr><td>${point.source_index}</td>
    <td>${escapeHtml(point.source_distance.raw)}</td><td>${escapeHtml(String(point.geometric_arc_length_angstrom))}</td>
    <td>${escapeHtml(point.value?.raw ?? '—')}</td><td>${escapeHtml(point.missing_reason || 'present')}</td>
    <td>${escapeHtml(point.layer_id || point.mapping_missing_reason || '—')}</td></tr>`).join('');
  openDialog('Raw point Charge provenance', 'PROVENANCE-ONLY SCALAR FIELD', `
    <p class="scope-warning">${escapeHtml(raw.warning)} These values cannot be selected as an analytical colour scale and are never called electrostatic potential. Valid summary and layer Charge are separate.</p>
    <dl><dt>Field</dt><dd><code>${escapeHtml(raw.field.field_id)}</code></dd><dt>Analytical display</dt><dd>disabled · ${escapeHtml(raw.field.analytical_series.missing_reason)}</dd>
      <dt>Charge sources</dt><dd>${escapeHtml(String(raw.field.charge_source_count))}</dd><dt>Mapping basis</dt><dd>${escapeHtml(raw.mapping_basis)}</dd></dl>
    <table class="provenance-files"><thead><tr><th>Point</th><th>MOLE Distance (source units)</th><th>Geometric arc (Å)</th><th>Raw Charge</th><th>Missing reason</th><th>Layer / mapping</th></tr></thead><tbody>${rows}</tbody></table>
    ${raw.points.length > 100 ? `<p class="muted">Showing 100 of ${raw.points.length} provenance rows; deterministic scalar export contains all rows.</p>` : ''}`);
}

function formatTolerance(value) {
  return Number.isFinite(Number(value)) ? Number(value).toLocaleString('en-US', { maximumFractionDigits: 6 }) : '—';
}

export function showDatasetQc(payload) {
  const analysis = payload.analysis;
  const config = analysis.analysis_configuration;
  const members = analysis.members;
  const annotations = payload.member_annotations || {};
  const bundle = payload.bundle || null;
  const preparation = bundle?.preparation || null;
  const verified = members.filter(member => member.independently_verified).length;
  const attested = members.length - verified;
  const labelCounts = {};
  let labelledCount = 0;
  let crossChainCount = 0;
  for (const member of members) {
    const entry = annotations[member.tunnel_id] || {};
    const labelList = Array.isArray(entry.classification_labels) ? entry.classification_labels : [];
    if (labelList.length) labelledCount += 1;
    for (const label of labelList) labelCounts[label.label] = (labelCounts[label.label] || 0) + 1;
    if (entry.mole_structure_chain_id && entry.mole_structure_chain_id !== member.chain_id) crossChainCount += 1;
  }
  const labelSummary = Object.entries(labelCounts)
    .sort(([first], [second]) => first.localeCompare(second))
    .map(([label, count]) => `${label}: ${count}`)
    .join(', ') || 'none';
  const structureRows = payload.structures.map(structure => `<tr>
    <td>${escapeHtml(structure.structure_id)}</td>
    <td>${escapeHtml(structure.pdb_ids.join(', ').toUpperCase())}</td>
    <td>${escapeHtml(structure.chain_ids.join(', '))}</td>
    <td>${escapeHtml(structure.domain_ids.join(', '))}</td>
    <td>${structure.tunnel_count}</td>
    <td>${escapeHtml(String(structure.format || 'pdb').toUpperCase())}</td>
    <td><code>${escapeHtml(structure.sha256)}</code></td>
  </tr>`).join('');
  const memberRows = members.map(member => {
    const entry = annotations[member.tunnel_id] || {};
    const labelList = Array.isArray(entry.classification_labels) ? entry.classification_labels.map(label => label.label).join(', ') : '';
    return `<tr>
    <td>${escapeHtml(shortName(member))}</td>
    <td><code>${escapeHtml(member.tunnel_id)}</code></td>
    <td>${escapeHtml(member.association_status)}</td>
    <td>${escapeHtml(member.qc.status)} (${member.qc.warning_count})</td>
    <td>${escapeHtml(labelList || '—')}</td>
    <td>${escapeHtml(entry.mole_structure_chain_id || '—')}</td>
  </tr>`;
  }).join('');
  const warnings = members.flatMap(member => member.qc.warnings.map(warning => ({ id: member.tunnel_id, warning })));
  const warningHtml = warnings.length
    ? `<ul>${warnings.slice(0, 40).map(item => `<li>${escapeHtml(item.id)}: ${escapeHtml(JSON.stringify(item.warning))}</li>`).join('')}</ul>${warnings.length > 40 ? `<p class="muted small">Showing 40 of ${warnings.length} member warnings.</p>` : ''}`
    : '<p>No member QC warnings. Ensemble and cross-member QC statuses are shown above.</p>';
  openDialog('Dataset QC & provenance', 'QUALITY CONTROL', `
    <h3>Dataset</h3><dl>
      <dt>Ensemble ID</dt><dd>${escapeHtml(analysis.ensemble_id)}</dd>
      <dt>Schema version</dt><dd>${escapeHtml(analysis.schema_version)}</dd>
      <dt>Protein</dt><dd>${escapeHtml(analysis.protein || '—')}</dd>
      <dt>Overall QC</dt><dd>${escapeHtml(analysis.qc.status)} · ensemble ${escapeHtml(analysis.qc.ensemble_qc_status || '—')} · cross-member ${escapeHtml(analysis.qc.cross_member_reference_status || '—')}</dd>
      <dt>Association summary</dt><dd>${verified} independently verified · ${attested} curated attested</dd>
      <dt>Classification labels</dt><dd>${labelledCount}/${members.length} labelled · ${escapeHtml(labelSummary)} · attested external labels, not biologically verified</dd>
      <dt>Declared MOLE subset chains</dt><dd>${crossChainCount} member(s) with a declared mole_structure_chain_id different from the domain chain</dd>
      <dt>Shared frame</dt><dd>${escapeHtml(analysis.alignment_reference.frame_name)} · <code>${escapeHtml(analysis.alignment_reference.reference_id)}</code></dd>
      <dt>Comparison tolerance</dt><dd>absolute ${formatTolerance(config.absolute_tolerance_angstrom)} Å · relative ${formatTolerance(config.relative_tolerance)} (dimensionless)</dd>
      ${preparation?.tolerances ? `<dt>Atom tolerance basis</dt><dd>RMS ${formatTolerance(preparation.tolerances.atom_rms_tolerance)} Å / max ${formatTolerance(preparation.tolerances.atom_max_tolerance)} Å · ${preparation.tolerances.non_default ? 'non-default, explicit' : 'alpha.3 defaults'} · ${escapeHtml(preparation.tolerances.basis_scope || 'selection-specific')}${preparation.tolerances.selection_digest ? ` · digest <code>${escapeHtml(String(preparation.tolerances.selection_digest).slice(0, 16))}</code>` : ''}<br>${escapeHtml(preparation.tolerances.basis || '')}</dd>` : ''}
      <dt>Bottleneck configuration</dt><dd>omit_start ${formatTolerance(config.omit_start_source_units)} source units · ${escapeHtml(config.start_boundary)} boundary · layout ${escapeHtml(config.layout)}</dd>
      <dt>Deduplicated structures</dt><dd>${payload.structures.length} unique aligned representation(s) for ${members.length} tunnel member(s) · formats ${escapeHtml((payload.validation?.structure_formats || []).map(value => String(value).toUpperCase()).join(', ') || '—')}</dd>
      <dt>Dataset source</dt><dd>${bundle ? `Relocatable dataset bundle <code>${escapeHtml(bundle.bundle_id || '')}</code> · manifest SHA256 <code>${escapeHtml(String(bundle.manifest_sha256 || '').slice(0, 24))}…</code> · ${escapeHtml(String(bundle.file_count ?? '—'))} files · import validation ${escapeHtml(bundle.verification?.import_status || 'not run')}` : (payload.dataset.kind === 'synthetic' ? 'Bundled synthetic fixture' : 'Authorized local dataset (validated in place; not bundled)')}</dd>
    </dl>
    <p class="scope-warning">Relative tolerance is dimensionless and scales by stored MOLE profile distance in unverified source units; nonzero values are caveated. Geometric similarity is not biological equivalence. Classification labels are attested external annotations, not independently computed or biologically verified.</p>
    <h3>Unique aligned structures</h3>
    <table class="provenance-files"><thead><tr><th>Structure ID</th><th>PDB</th><th>Chain(s)</th><th>Domain(s)</th><th>Tunnels</th><th>Format</th><th>SHA256</th></tr></thead><tbody>${structureRows}</tbody></table>
    <h3>Member association & QC</h3>
    <table class="provenance-files"><thead><tr><th>Tunnel</th><th>Tunnel ID</th><th>Association</th><th>Member QC</th><th>Labels</th><th>MOLE chain</th></tr></thead><tbody>${memberRows}</tbody></table>
    <h3>Warnings</h3>${warningHtml}
    <h3>Deterministic exports</h3><p>${escapeHtml((payload.exports?.documents || []).join(', '))}</p>
    <h3>Units & scope</h3><p>Aligned coordinates, geometric arc length, centerline length and Hausdorff distances are Cartesian ångströms. Stored MOLE distances, omit-start and radii are unverified source units. No unit conversion, profile resampling or scientific recalculation is performed by the GUI.</p>`);
}

export function showHelp(catalog) {
  const cyp = catalog?.datasets.find(item => item.id === 'cyp3a4');
  openDialog('Local scientific workbench', 'PRIVATE BETA · SOURCE CANDIDATE', `
    <h3>Purpose</h3><p>Explore validated comparative schema 1.1 exports and their corresponding final aligned structures. Mol* renders the molecular scene; Plotly.js displays the exported radius profiles and pairwise geometry. Selection is synchronized across views.</p>
    <h3>Bundled demonstrations</h3><p>Every bundled synthetic demonstration is listed directly in the <strong>Dataset</strong> selector in the header: the default synthetic benchmark, the geometry demonstration (Demo A), the physicochemistry demonstration (Demo B) and the QC demonstrations (C1 association and geometry, C2 missing values, C3 partial property record). Select a demonstration and press <em>Load selected dataset</em>. Demonstration bundles are read automatically from the installed application resources; no path entry, download or application restart is required. Synthetic demonstrations contain invented values with no biological meaning, and QC demonstrations contain intentional quality-control content.</p>
    <h3>Genuine scientific data</h3><p>Genuine data is never bundled with the installer. Use <strong>Configure genuine dataset…</strong> (shown in the dataset summary while CYP3A4 is not loaded) or open the About dialog from the selector. Choose the extracted authorized Task 06 package folder containing <code>examples/cyp3a4_ensemble/manifest.json</code>, then press <em>Configure and load</em>. The loader validates schema 1.1, the shared alignment frame and every SHA256 before displaying anything; an incompatible folder is rejected and the current dataset remains active. No command-line option or restart is needed.</p>
    <p>${escapeHtml(cyp?.reason || 'Configure the genuine dataset folder to enable CYP3A4.')}</p>
    <h3>Prepared dataset bundles</h3><p>Use <strong>Open prepared dataset…</strong> in the header and press <strong>Browse…</strong> to choose the folder through the native folder chooser on this computer (the typed path field remains available as an advanced alternative). The folder must directly contain <code>bundle.json</code> and <code>manifest.json</code> of a prepared dataset bundle (created with <code>python3 -m tunnelome_core.dataset_bundle create --manifest manifest.json --output-dir &lt;bundle&gt;</code>). Cancelling the chooser changes nothing. A bundle stores byte-identical sources under <code>sources/</code> with relative SHA256-pinned paths only — no developer-specific absolute paths — and can be moved or copied freely. Every bundled file SHA256 is re-verified before the dataset loads. Raw PDB or MOLE files cannot be opened directly.</p>
    <p>Aligned structures may be PDB or mmCIF; Mol* parses each structure with its declared format (mmCIF via <code>mmcif</code>) in the shared reference frame, preserving tunnel–structure associations.</p>
    <h3>Scientific conventions</h3><ul><li>Geometric coordinates, arc lengths and Hausdorff distances: ångströms (Å).</li><li>MOLE stored distances and radii: unverified source units, preserved verbatim.</li><li>Bottlenecks: existing core configuration and point indices; diamonds mark their positions.</li><li>Rendering uses standard PDB transport at 0.001 Å coordinate precision and mmCIF author coordinates verbatim; full-precision exported values remain in plots, tables and provenance.</li><li>Classification labels are attested external labels pinned by SHA256; they are not independently computed, biologically verified or biological-equivalence claims.</li></ul>
    <p class="scope-warning">Geometric similarity is not biological equivalence. No tunnel detection, alignment, clustering, consensus inference, statistical inference, or unit conversion is performed.</p>
    <h3>Original physicochemistry</h3><p>PC-extended prepared bundles add separate original and layer-weighted summaries, exact-precision layer profiles, residue information and source provenance. MOLE source Distance remains in source units and is never substituted by Cartesian arc length. Missing values are explicit, never zero. Raw GPCR default-zero point Charge is provenance-only; valid summary/layer Charge remains available. No aligned property statistics or biological inference is performed.</p>
    <h3>Local-only operation</h3><p>The Python server binds to loopback and serves vendored open-source assets. It does not upload datasets. Restricted genuine fixtures are never included in the Git repository.</p>`);
}

export function closeDialog() {
  dialog.close();
}
