"""Modular scientific core for Tunnelome Workbench (v0.1.0-alpha.1)."""

from .analysis import (
    BottleneckResult,
    BoundaryPolicy,
    EquivalenceResult,
    bottleneck_radius,
    calculate_bottleneck,
    compare_profiles,
    profiles_equivalent,
)
from .comparative import (
    BIOLOGICAL_EQUIVALENCE_STATEMENT,
    ComparativeAnalysisError,
    SCHEMA_VERSION as COMPARATIVE_SCHEMA_VERSION,
    build_comparative_analysis,
    centerline_length,
    comparative_csv_documents,
    geometric_arc_lengths,
    radius_statistics,
    write_comparative_outputs,
)
from .dataset_bundle import (
    DatasetBundleError,
    create_bundle,
    verify_bundle,
)
from .ensemble import (
    EnsembleImportError,
    EnsembleImportResult,
    import_ensemble,
    write_ensemble_outputs,
    write_rejection_report,
)
from .import_prepare import (
    ImportPreparationError,
    prepare_dataset,
    write_preparation_result,
)
from .mmcif import (
    MMcifStructureError,
    read_mmcif_atoms,
    read_mmcif_atoms_text,
    read_mmcif_entry_id,
)
from .models import (
    DEFAULT_RAW_FRAME_NAME,
    FRAME_KIND_REFERENCE,
    FRAME_KIND_STRUCTURE,
    UNSPECIFIED_FRAME_ID,
    FrameIdentity,
    ProfilePoint,
    TunnelProfile,
)
from .mole import MoleProfileError, parse_mole_profile, read_mole_profile
from .qc import build_qc_report, profile_warnings
from .physicochemistry import import_member_extension, read_mole_json, read_mole_xml, validate_member_extension
from .physicochemistry_bundle import create_source_bundle, verify_source_bundle
from .physicochemistry_export import write_physicochemistry_outputs
from .physicochemistry_model import PhysicochemistryError
from .physicochemistry_source import (
    build_source_analysis, prepare_cyp3a4_source_dataset, prepare_gpcr_source_dataset,
    prepare_ensemble_extension, prepare_gpcr_ensemble_extension,
)
from .transform import (
    DEFAULT_SOURCE_FRAME_NAME,
    DEFAULT_TARGET_FRAME_NAME,
    RigidTransform,
    TransformError,
    read_overprot_rotation_json,
    transformation_invariants,
)

__version__ = "0.1.0a1"
RELEASE_TAG = "v0.1.0-alpha.1"

__all__ = [
    "BIOLOGICAL_EQUIVALENCE_STATEMENT",
    "BottleneckResult",
    "BoundaryPolicy",
    "COMPARATIVE_SCHEMA_VERSION",
    "ComparativeAnalysisError",
    "DEFAULT_RAW_FRAME_NAME",
    "DEFAULT_SOURCE_FRAME_NAME",
    "DEFAULT_TARGET_FRAME_NAME",
    "DatasetBundleError",
    "FRAME_KIND_REFERENCE",
    "FRAME_KIND_STRUCTURE",
    "FrameIdentity",
    "EquivalenceResult",
    "EnsembleImportError",
    "EnsembleImportResult",
    "ImportPreparationError",
    "MMcifStructureError",
    "MoleProfileError",
    "ProfilePoint",
    "RELEASE_TAG",
    "RigidTransform",
    "TransformError",
    "TunnelProfile",
    "UNSPECIFIED_FRAME_ID",
    "__version__",
    "bottleneck_radius",
    "build_comparative_analysis",
    "build_qc_report",
    "calculate_bottleneck",
    "centerline_length",
    "compare_profiles",
    "comparative_csv_documents",
    "create_bundle",
    "geometric_arc_lengths",
    "import_ensemble",
    "parse_mole_profile",
    "prepare_dataset",
    "prepare_cyp3a4_source_dataset",
    "prepare_gpcr_source_dataset",
    "prepare_ensemble_extension",
    "prepare_gpcr_ensemble_extension",
    "build_source_analysis",
    "create_source_bundle",
    "import_member_extension",
    "read_mole_json",
    "read_mole_xml",
    "validate_member_extension",
    "verify_source_bundle",
    "write_physicochemistry_outputs",
    "PhysicochemistryError",
    "profile_warnings",
    "profiles_equivalent",
    "radius_statistics",
    "read_mmcif_atoms",
    "read_mmcif_atoms_text",
    "read_mmcif_entry_id",
    "read_mole_profile",
    "read_overprot_rotation_json",
    "transformation_invariants",
    "verify_bundle",
    "write_comparative_outputs",
    "write_ensemble_outputs",
    "write_preparation_result",
    "write_rejection_report",
]
