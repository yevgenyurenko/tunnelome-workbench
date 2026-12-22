import { escapeHtml } from './geometry.js';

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
  openDialog(member.tunnel_id, 'SCIENTIFIC PROVENANCE', `
    <h3>Identity & coordinate frame</h3><dl>
      <dt>Structure / chain</dt><dd>${escapeHtml(member.pdb_id.toUpperCase())} / ${escapeHtml(member.chain_id)}</dd>
      <dt>Domain</dt><dd>${escapeHtml(member.domain_id)}</dd><dt>Independent unit</dt><dd>${escapeHtml(member.independent_unit_id)}</dd>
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
