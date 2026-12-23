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
  openDialog('Local scientific workbench', 'ABOUT TASK 07A', `
    <h3>Purpose</h3><p>Explore validated comparative schema 1.1 exports and their corresponding final aligned structures. Mol* renders the molecular scene; Plotly.js displays the exported radius profiles and pairwise geometry. Selection is synchronized across views.</p>
    <h3>Launch</h3><p><code>python3 -m tunnelome_gui</code></p>
    <p>Windows demonstrator with authorized local CYP3A4 data:</p>
    <p><code>Start_Tunnelome_Workbench.bat --cyp3a4-root C:\\path\\to\\extracted_Task06_package</code></p>
    <p>Linux (repository or extracted package):</p><p><code>python3 -m tunnelome_gui --cyp3a4-root /path/to/authorized_fixtures</code></p>
    <p>The same root can be supplied through <code>TUNNELOME_EXTERNAL_FIXTURES_DIR</code> before launching. Genuine fixtures are never bundled; the loader validates schema 1.1, shared frame and every SHA256 before displaying data.</p>
    <p>${escapeHtml(cyp?.reason || 'Configure the genuine fixture root to enable CYP3A4.')}</p>
    <h3>Prepared dataset bundles</h3><p>Use <strong>Open prepared dataset…</strong> in the header and enter the absolute folder of a prepared dataset bundle (created with <code>python3 -m tunnelome_core.dataset_bundle create --manifest manifest.json --output-dir &lt;bundle&gt;</code>). A bundle stores byte-identical sources under <code>sources/</code> with relative SHA256-pinned paths only — no developer-specific absolute paths — and can be moved or copied freely. Every bundled file SHA256 is re-verified before the dataset loads. The optional <code>--datasets-dir</code> flag lists bundles placed in a folder at startup; no command-line option is required to open a bundle from the GUI.</p>
    <p>Aligned structures may be PDB or mmCIF; Mol* parses each structure with its declared format (mmCIF via <code>mmcif</code>) in the shared reference frame, preserving tunnel–structure associations.</p>
    <h3>Scientific conventions</h3><ul><li>Geometric coordinates, arc lengths and Hausdorff distances: ångströms (Å).</li><li>MOLE stored distances and radii: unverified source units, preserved verbatim.</li><li>Bottlenecks: existing core configuration and point indices; diamonds mark their positions.</li><li>Rendering uses standard PDB transport at 0.001 Å coordinate precision and mmCIF author coordinates verbatim; full-precision exported values remain in plots, tables and provenance.</li><li>Classification labels are attested external labels pinned by SHA256; they are not independently computed, biologically verified or biological-equivalence claims.</li></ul>
    <p class="scope-warning">Geometric similarity is not biological equivalence. No tunnel detection, alignment, clustering, consensus inference, statistical inference, or unit conversion is performed.</p>
    <h3>Local-only operation</h3><p>The Python server binds to loopback and serves vendored open-source assets. It does not upload datasets. Restricted genuine fixtures are never included in the Git repository.</p>`);
}

export function closeDialog() {
  dialog.close();
}
