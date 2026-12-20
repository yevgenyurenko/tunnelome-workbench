export const TUNNEL_COLORS = ['#20b8aa', '#f2a65a', '#72a7ef', '#dd76a5', '#a5d76e', '#b59ce8', '#f08080'];

export const shortName = member => `${member.pdb_id.toUpperCase()} · T${member.tunnel_number}`;
export const hexToInt = hex => Number.parseInt(hex.slice(1), 16);
export const formatNumber = (value, digits = 3) => Number(value).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
export const escapeHtml = value => String(value).replace(/[&<>"']/g, character => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[character]);

function atomRecord(serial, name, residue, point, element) {
  const coordinate = key => Number(point[key]).toFixed(3).padStart(8);
  const atomName = name.padStart(2).padEnd(4).slice(0, 4);
  return `HETATM${String(serial).padStart(5)} ${atomName} ${residue} T   1    ${coordinate('aligned_x')}${coordinate('aligned_y')}${coordinate('aligned_z')}  1.00 20.00          ${element.padStart(2)}  `;
}

/** Standard PDB is a Mol* transport only; full-precision values stay in analysis JSON. */
export function centerlinePdb(member) {
  const lines = [
    `HEADER    TUNNEL CENTERLINE ${member.tunnel_id}`,
    'REMARK   1 ALIGNED CARTESIAN COORDINATES IN ANGSTROM; PDB PRECISION 0.001 A',
    `REMARK   2 SOURCE MEMBER ${member.tunnel_id}`,
  ];
  member.points.forEach((point, index) => {
    const name = `C${(index + 1).toString(36).toUpperCase()}`;
    lines.push(atomRecord(index + 1, name, 'TUN', point, 'C'));
  });
  for (let index = 1; index < member.points.length; index += 1) {
    lines.push(`CONECT${String(index).padStart(5)}${String(index + 1).padStart(5)}`);
  }
  lines.push('END', '');
  return lines.join('\n');
}

export function bottleneckPdb(member) {
  const point = member.points[member.bottleneck.point_index];
  if (!point) throw new Error(`Bottleneck index is missing for ${member.tunnel_id}.`);
  return [
    `HEADER    CONFIGURED BOTTLENECK ${member.tunnel_id}`,
    'REMARK   1 ALIGNED CARTESIAN COORDINATES IN ANGSTROM; PDB PRECISION 0.001 A',
    atomRecord(1, 'O', 'BNL', point, 'O'), 'END', '',
  ].join('\n');
}
