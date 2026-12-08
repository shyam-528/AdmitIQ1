"""SQLAlchemy models for the AdmitIQ database.

Importing this package registers every table on :class:`Base.metadata`;
Alembic's ``env.py`` and the schema tests rely on that side effect.
"""

from app.db.models.admin import AdminAuditLog, CoverageSnapshot, DataConflict, DataGap
from app.db.models.admissions import (
    AdmissionRecord,
    CounsellingRound,
    EligibilityRule,
    FeeStructure,
    SeatMatrix,
)
from app.db.models.base import Base
from app.db.models.lookups import (
    AdmissionSystem,
    BranchTaxonomy,
    Campus,
    CategoryCode,
    College,
    CollegeAlias,
    Course,
    Examination,
    PlacementStatistics,
    QuotaCode,
)
from app.db.models.research import (
    ApiUsageLog,
    DataSource,
    ResearchJob,
    SourceDocument,
    VerificationLog,
)
from app.db.models.students import (
    SavedCollege,
    SavedPrediction,
    Student,
    TrackerItem,
    User,
)

__all__ = [
    "AdminAuditLog",
    "AdmissionRecord",
    "AdmissionSystem",
    "ApiUsageLog",
    "Base",
    "BranchTaxonomy",
    "Campus",
    "CategoryCode",
    "College",
    "CollegeAlias",
    "CounsellingRound",
    "Course",
    "CoverageSnapshot",
    "DataConflict",
    "DataGap",
    "DataSource",
    "EligibilityRule",
    "Examination",
    "FeeStructure",
    "PlacementStatistics",
    "QuotaCode",
    "ResearchJob",
    "SavedCollege",
    "SavedPrediction",
    "SeatMatrix",
    "SourceDocument",
    "Student",
    "TrackerItem",
    "User",
    "VerificationLog",
]
