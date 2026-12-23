export const TUNNEL_COLORS = ['#20b8aa', '#f2a65a', '#72a7ef', '#dd76a5', '#a5d76e', '#b59ce8', '#f08080'];

export const domainShort = member => {
  const domain = String(member.domain_id || '');
  const lower = domain.toLowerCase();
  const prefix = `${member.pdb_id}_${member.chain_id}_`.toLowerCase();
  if (lower.startsWith(prefix)) return domain.slice(prefix.length);
  const compactPrefix = `${member.pdb_id}${member.chain_id}`.toLowerCase();
  if (lower.startsWith(compactPrefix) && domain.length > compactPrefix.length) {
    return domain.slice(compactPrefix.length);
  }
  return domain;
};

/** Compact but unambiguous: structure · chain · domain · tunnel number. */
export const shortName = member => `${member.pdb_id.toUpperCase()}·${member.chain_id}·D${domainShort(member)}·T${member.tunnel_number}`;

export const identity = member => ({
  structure: String(member.pdb_id).toUpperCase(),
  chain: member.chain_id,
  domain: member.domain_id,
  tunnel: `T${member.tunnel_number}`,
  tunnelId: member.tunnel_id,
});

export const fullIdentity = member => {
  const item = identity(member);
  return `${item.structure} · chain ${item.chain} · domain ${item.domain} · tunnel ${item.tunnel} (${item.tunnelId})`;
};

/** Optional display metadata resolved from the SHA256-validated manifest. */
export const memberAnnotation = (member, annotations) => annotations?.[member.tunnel_id] || {};
export const memberLabels = (member, annotations) => {
  const labels = memberAnnotation(member, annotations).classification_labels;
  return Array.isArray(labels) ? labels.map(label => String(label.label || '')).filter(Boolean) : [];
};
export const memberMoleChain = (member, annotations) => {
  const chain = memberAnnotation(member, annotations).mole_structure_chain_id;
  return typeof chain === 'string' && chain ? chain : null;
};
export const memberLabelsText = (member, annotations) => {
  const labels = memberLabels(member, annotations);
  return labels.length ? labels.join(', ') : '—';
};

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
  const item = identity(member);
  const lines = [
    `HEADER    TUNNEL CENTERLINE ${member.tunnel_id}`,
    'REMARK   1 ALIGNED CARTESIAN COORDINATES IN ANGSTROM; PDB PRECISION 0.001 A',
    `REMARK   2 SOURCE MEMBER ${member.tunnel_id}`,
    `REMARK   3 STRUCTURE ${item.structure} CHAIN ${item.chain} DOMAIN ${item.domain} TUNNEL ${item.tunnel}`,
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
