"""V2D-PPQ · Cutting room (CR1-CR8).

See ``docs/design/textile_modules.md`` §3 for the design.

CR1 ships the persistence model: Marker, MarkerSize, CutOrder,
Bundle. CR2 adds the service layer (plan / lay / cut / utilisation +
inventory wiring). CR3 exposes the HTTP surface at
``/api/v1/cutting``.
"""

from app.modules.cutting import models  # noqa: F401  (registers with Base.metadata)
