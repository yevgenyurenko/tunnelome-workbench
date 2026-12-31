"""Minimal read-only mmCIF ``_atom_site`` reader (Python standard library only).

Extracts ``ATOM`` records from an mmCIF ``_atom_site`` loop with the same atom
identity tuple used by the PDB structure reader in ``tunnelome_core.ensemble``:
``(model, serial, chain, atom_name, altloc, resname, resseq, insertion_code)``.

Scope and limits: only the fields needed for structure identity and transform
verification are read; quoted values are decoded; multiline semicolon text
fields inside the atom loop are rejected (fail-closed); ``HETATM`` records are
skipped; malformed rows raise ``MMcifStructureError``. Coordinates and
identities are never modified.
"""

from __future__ import annotations

import math
from pathlib import Path
from .verified_io import read_text

_MISSING_VALUES = {".", "?"}


class MMcifStructureError(ValueError):
    """Raised when an mmCIF structure file cannot be parsed unambiguously."""


def _cif_tokens(line: str) -> list[str]:
    tokens: list[str] = []
    index = 0
    length = len(line)
    while index < length:
        while index < length and line[index] in " \t":
            index += 1
        if index >= length:
            break
        char = line[index]
        if char in "'\"":
            quote = char
            end = index + 1
            while end < length and not (
                line[end] == quote and (end + 1 >= length or line[end + 1] in " \t")
            ):
                end += 1
            tokens.append(line[index + 1:end])
            index = end + 1
        else:
            end = index
            while end < length and line[end] not in " \t":
                end += 1
            tokens.append(line[index:end])
            index = end
    return tokens


def _parse_atom_site_lines(
    lines: list[str], label: str
) -> tuple[list[str], list[list[str]]]:
    index = 0
    count = len(lines)
    while index < count:
        resolved = lines[index].strip()
        if resolved == "loop_":
            cursor = index + 1
            tags: list[str] = []
            while cursor < count and lines[cursor].strip().startswith("_"):
                tags.append(lines[cursor].strip())
                cursor += 1
            if tags and tags[0].lower().startswith("_atom_site."):
                columns = [tag.split(".", 1)[1] for tag in tags]
                rows: list[list[str]] = []
                row_index = cursor
                while row_index < count:
                    raw = lines[row_index].strip()
                    if not raw:
                        row_index += 1
                        continue
                    if raw == "#" or raw == "loop_" or raw.startswith("_") or raw.startswith("data_"):
                        break
                    if raw.startswith(";"):
                        raise MMcifStructureError(
                            f"{label}:{row_index + 1}: multiline text fields are not "
                            "supported inside the _atom_site loop"
                        )
                    rows.append(_cif_tokens(raw))
                    row_index += 1
                return columns, rows
            index = max(cursor, index + 1)
            continue
        index += 1
    raise MMcifStructureError(f"{label}: no _atom_site loop found")


def parse_atom_site_loop(
    path: str | Path, context: str | None = None
) -> tuple[list[str], list[list[str]]]:
    """Return ``(column_names, rows)`` for the first mmCIF ``_atom_site`` loop."""
    file_path = Path(path)
    label = context or str(file_path)
    try:
        text = read_text(file_path, encoding="utf-8", errors="replace")
    except OSError as exc:
        raise MMcifStructureError(f"{label}: cannot read mmCIF file: {exc}") from exc
    return _parse_atom_site_lines(text.splitlines(), label)


def read_mmcif_entry_id(path: str | Path, context: str | None = None) -> str:
    """Return the mmCIF entry identifier (``_entry.id`` or ``data_`` block name)."""
    file_path = Path(path)
    label = context or str(file_path)
    try:
        lines = read_text(file_path, encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        raise MMcifStructureError(f"{label}: cannot read mmCIF file: {exc}") from exc
    data_name: str | None = None
    entry_id: str | None = None
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if data_name is None and line.lower().startswith("data_"):
            data_name = line[5:].strip()
        if entry_id is None and line.lower().startswith("_entry.id"):
            tokens = _cif_tokens(line)
            if len(tokens) >= 2:
                entry_id = tokens[1].strip()
        if data_name is not None and entry_id is not None:
            break
    value = entry_id or data_name
    if not value:
        raise MMcifStructureError(f"{label}: cannot determine mmCIF entry identifier")
    return value.split()[0]


def read_mmcif_atoms(
    path: str | Path,
    *,
    chain_id: str | None = None,
    context: str | None = None,
) -> dict[tuple[object, ...], tuple[float, float, float]]:
    """Read mmCIF ``ATOM`` records with the shared PDB-compatible atom key."""
    file_path = Path(path)
    label = context or str(file_path)
    try:
        text = read_text(file_path, encoding="utf-8", errors="replace")
    except OSError as exc:
        raise MMcifStructureError(f"{label}: cannot read mmCIF file: {exc}") from exc
    return read_mmcif_atoms_text(text, chain_id=chain_id, context=label)


def read_mmcif_atoms_text(
    text: str,
    *,
    chain_id: str | None = None,
    context: str = "<mmcif-text>",
) -> dict[tuple[object, ...], tuple[float, float, float]]:
    """Read mmCIF ``ATOM`` records from already-decoded mmCIF text.

    Identity fields prefer author numbering (``auth_asym_id``, ``auth_atom_id``,
    ``auth_comp_id``, ``auth_seq_id``) because deposited PDB-format payloads
    (e.g. MOLE structure subsets) use author numbering. ``label_alt_id`` supplies
    the altloc and ``pdbx_PDB_ins_code`` the insertion code.
    """
    label = context
    columns, rows = _parse_atom_site_lines(text.splitlines(), label)
    index = {name: position for position, name in enumerate(columns)}
    required = ("group_PDB", "Cartn_x", "Cartn_y", "Cartn_z")
    missing = [name for name in required if name not in index]
    if missing:
        raise MMcifStructureError(
            f"{label}: _atom_site is missing required columns: {', '.join(missing)}"
        )

    def column(*candidates: str) -> str | None:
        for candidate in candidates:
            if candidate in index:
                return candidate
        return None

    atom_column = column("auth_atom_id", "label_atom_id")
    chain_column = column("auth_asym_id", "label_asym_id")
    comp_column = column("auth_comp_id", "label_comp_id")
    seq_column = column("auth_seq_id", "label_seq_id")
    if atom_column is None or chain_column is None or comp_column is None or seq_column is None:
        raise MMcifStructureError(
            f"{label}: _atom_site lacks atom/chain/residue identity columns"
        )
    alt_column = column("label_alt_id")
    ins_column = column("pdbx_PDB_ins_code")
    id_column = column("id")
    model_column = column("pdbx_PDB_model_num")

    atoms: dict[tuple[object, ...], tuple[float, float, float]] = {}
    for row_number, row in enumerate(rows, start=1):
        if len(row) != len(columns):
            raise MMcifStructureError(
                f"{label}: _atom_site row {row_number} has {len(row)} values for "
                f"{len(columns)} columns"
            )
        if row[index["group_PDB"]] != "ATOM":
            continue
        chain = row[index[chain_column]].strip()
        if chain_id is not None and chain != chain_id:
            continue
        try:
            model_value = row[index[model_column]] if model_column else "1"
            model = 1 if model_value in _MISSING_VALUES else int(model_value)
            serial_value = row[index[id_column]] if id_column else str(row_number)
            serial = row_number if serial_value in _MISSING_VALUES else int(serial_value)
            resseq = int(row[index[seq_column]])
            coordinates = (
                float(row[index["Cartn_x"]]),
                float(row[index["Cartn_y"]]),
                float(row[index["Cartn_z"]]),
            )
        except ValueError as exc:
            raise MMcifStructureError(
                f"{label}: _atom_site row {row_number}: invalid numeric value: {exc}"
            ) from exc
        if not all(math.isfinite(value) for value in coordinates):
            raise MMcifStructureError(
                f"{label}: _atom_site row {row_number}: non-finite coordinate"
            )
        altloc = row[index[alt_column]].strip() if alt_column else ""
        altloc = "" if altloc in _MISSING_VALUES else altloc
        insertion = row[index[ins_column]].strip() if ins_column else ""
        insertion = "" if insertion in _MISSING_VALUES else insertion
        component = row[index[comp_column]].strip()
        atom_name = row[index[atom_column]].strip()
        key = (model, serial, chain, atom_name, altloc, component, resseq, insertion)
        if key in atoms:
            raise MMcifStructureError(
                f"{label}: duplicate ATOM identity {key} at _atom_site row {row_number}"
            )
        atoms[key] = coordinates
    if not atoms:
        suffix = f" for chain {chain_id}" if chain_id is not None else ""
        raise MMcifStructureError(f"{label}: no ATOM records{suffix}")
    return atoms
