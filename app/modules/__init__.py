"""Module registry. Importing this package transitively imports every module's
SQLAlchemy models so they're registered against ``app.db.Base.metadata``.

As new modules are added (Phase 1+), append imports below.
"""

from app.modules import core_  # noqa: F401
from app.modules import base  # noqa: F401
from app.modules import master  # noqa: F401
from app.modules import inventory  # noqa: F401
from app.modules import purchase  # noqa: F401
from app.modules import sales  # noqa: F401
from app.modules import production  # noqa: F401
from app.modules import planning  # noqa: F401
from app.modules import quality  # noqa: F401
from app.modules import costing  # noqa: F401
from app.modules import ai  # noqa: F401
from app.modules import workflow  # noqa: F401
from app.modules import maintenance  # noqa: F401
from app.modules import hr  # noqa: F401
from app.modules import finance  # noqa: F401
from app.modules import analytics  # noqa: F401
from app.modules import mes  # noqa: F401
from app.modules import cutting  # noqa: F401
from app.modules import iam  # noqa: F401

# V2D-CHM — Specialty Chemicals edition (Goulston).
from app.modules import formulation  # noqa: F401
from app.modules import batch  # noqa: F401
from app.modules import qa_release  # noqa: F401
from app.modules import regulatory  # noqa: F401
from app.modules import cts  # noqa: F401
from app.modules import lab  # noqa: F401
from app.modules import chem_ai  # noqa: F401
