import { escapeHtml, identity, shortName } from './geometry.js';

const dialog = document.getElementById('info-dialog');
const content = document.getElementById('dialog-content');

function openDialog(title, eyebrow, html) {
  document.getElementById('dialog-title').textContent = title;
  document.getElementById('dialog-eyebrow').textContent = eyebrow;
  content.innerHTML = html;
  dialog.showModal();
}

export function showProvenance(member, analysis, structure) {
  const provenance = member.provenance;
  const files = Object.entries(provenance.sources).map(([kind, source]) => `<tr><td>${escapeHtml(kind.replaceAll('_', ' '))}</td><td>${escapeHtml(source.path)}</td><td><code>${escapeHtml(source.sha256)}</code></td></tr>`).join('');
  const warnings = member.qc.warnings.length
    ? `<ul>${member.qc.warnings.map(warning => `<li>${escapeHtml(JSON.stringify(warning))}</li>`).join('')}</ul>`
    : '<p>No member QC warnings. Ensemble and cross-member statuses remain visible in the dataset summary.</p>';
  const item = identity(member);
  openDialog(shortName(member), 'SCIENTIFIC PROVENANCE', `
    <h3>Identity & coordinate frame</h3><dl>
      <dt>Structure (PDB)</dt><dd>${escapeHtml(item.structure)}</dd>
      <dt>Chain</dt><dd>${escapeHtml(item.chain)}</dd>
      <dt>Domain</dt><dd>${escapeHtml(item.domain)}</dd>
      <dt>Tunnel</dt><dd>${escapeHtml(item.tunnel)} · <code>${escapeHtml(item.tunnelId)}</code></dd>
      <dt>Structure ID</dt><dd>${escapeHtml(structure.structure_id)} · deduplicated aligned representation</dd>
      <dt>Independent unit</dt><dd>${escapeHtml(member.independent_unit_id)}</dd>
      <dt>Aligned frame</dt><dd>${escapeHtml(provenance.aligned_profile_frame.name)} (reference)</dd>
      <dt>Alignment reference</dt><dd><code>${escapeHtml(analysis.alignment_reference.reference_id)}</code></dd>
      <dt>Aligned PDB</dt><dd>${escapeHtml(structure.relative_path)}<br>SHA256 verified: <code>${escapeHtml(structure.sha256)}</code></dd>
      <dt>Transform</dt><dd>${escapeHtml(provenance.transform.transform_id)} · ${escapeHtml(provenance.transform.direction)}</dd>
    </dl>
    <h3>Association & QC</h3><dl><dt>Status</dt><dd>${escapeHtml(member.association_status)}</dd><dt>Independently verified</dt><dd>${member.independently_verified}</dd><dt>Member / ensemble QC</dt><dd>${escapeHtml(member.qc.status)} / ${escapeHtml(analysis.qc.status)}</dd></dl>${warnings}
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
  const verified = members.filter(member => member.independently_verified).length;
  const attested = members.length - verified;
  const structureRows = payload.structures.map(structure => `<tr>
    <td>${escapeHtml(structure.structure_id)}</td>
    <td>${escapeHtml(structure.pdb_ids.join(', ').toUpperCase())}</td>
    <td>${escapeHtml(structure.chain_ids.join(', '))}</td>
    <td>${escapeHtml(structure.domain_ids.join(', '))}</td>
    <td>${structure.tunnel_count}</td>
    <td><code>${escapeHtml(structure.sha256)}</code></td>
  </tr>`).join('');
  const memberRows = members.map(member => `<tr>
    <td>${escapeHtml(shortName(member))}</td>
    <td><code>${escapeHtml(member.tunnel_id)}</code></td>
    <td>${escapeHtml(member.association_status)}</td>
    <td>${escapeHtml(member.qc.status)} (${member.qc.warning_count})</td>
  </tr>`).join('');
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
      <dt>Shared frame</dt><dd>${escapeHtml(analysis.alignment_reference.frame_name)} · <code>${escapeHtml(analysis.alignment_reference.reference_id)}</code></dd>
      <dt>Comparison tolerance</dt><dd>absolute ${formatTolerance(config.absolute_tolerance_angstrom)} Å · relative ${formatTolerance(config.relative_tolerance)} (dimensionless)</dd>
      <dt>Bottleneck configuration</dt><dd>omit_start ${formatTolerance(config.omit_start_source_units)} source units · ${escapeHtml(config.start_boundary)} boundary · layout ${escapeHtml(config.layout)}</dd>
      <dt>Deduplicated structures</dt><dd>${payload.structures.length} unique aligned representation(s) for ${members.length} tunnel member(s)</dd>
    </dl>
    <p class="scope-warning">Relative tolerance is dimensionless and scales by stored MOLE profile distance in unverified source units; nonzero values are caveated. Geometric similarity is not biological equivalence.</p>
    <h3>Unique aligned structures</h3>
    <table class="provenance-files"><thead><tr><th>Structure ID</th><th>PDB</th><th>Chain(s)</th><th>Domain(s)</th><th>Tunnels</th><th>SHA256</th></tr></thead><tbody>${structureRows}</tbody></table>
    <h3>Member association & QC</h3>
    <table class="provenance-files"><thead><tr><th>Tunnel</th><th>Tunnel ID</th><th>Association</th><th>Member QC</th></tr></thead><tbody>${memberRows}</tbody></table>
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
    <h3>Scientific conventions</h3><ul><li>Geometric coordinates, arc lengths and Hausdorff distances: ångströms (Å).</li><li>MOLE stored distances and radii: unverified source units, preserved verbatim.</li><li>Bottlenecks: existing core configuration and point indices; diamonds mark their positions.</li><li>Rendering uses standard PDB transport at 0.001 Å coordinate precision; full-precision exported values remain in plots, tables and provenance.</li></ul>
    <p class="scope-warning">Geometric similarity is not biological equivalence. No tunnel detection, alignment, clustering, consensus inference, statistical inference, or unit conversion is performed.</p>
    <h3>Local-only operation</h3><p>The Python server binds to loopback and serves vendored open-source assets. It does not upload datasets. Restricted genuine fixtures are never included in the Git repository.</p>`);
}

export function closeDialog() {
  dialog.close();
}
