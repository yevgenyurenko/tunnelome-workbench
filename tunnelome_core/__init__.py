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
from .ensemble import (
    EnsembleImportError,
    EnsembleImportResult,
    import_ensemble,
    write_ensemble_outputs,
    write_rejection_report,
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
    "FRAME_KIND_REFERENCE",
    "FRAME_KIND_STRUCTURE",
    "FrameIdentity",
    "EquivalenceResult",
    "EnsembleImportError",
    "EnsembleImportResult",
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
    "geometric_arc_lengths",
    "import_ensemble",
    "parse_mole_profile",
    "profile_warnings",
    "profiles_equivalent",
    "radius_statistics",
    "read_mole_profile",
    "read_overprot_rotation_json",
    "transformation_invariants",
    "write_comparative_outputs",
    "write_ensemble_outputs",
    "write_rejection_report",
]
