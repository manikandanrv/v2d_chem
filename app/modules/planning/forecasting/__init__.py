"""Phase 2c.6 demand forecasting subpackage.

Heavy deps (statsmodels, pandas, numpy) live behind an optional install
group ``forecasting``. The service module imports them lazily so the rest
of the codebase keeps starting in environments that haven't installed
the extras.
"""

from app.modules.planning.forecasting import service  # noqa: F401
