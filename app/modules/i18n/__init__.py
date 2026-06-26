"""Phase 3a — i18n contract endpoints. Surfaces the supported locales
and the stable error-code → English-fallback dictionary so web/mobile
can ship local translations against a known set."""

from app.modules.i18n.router import router  # noqa: F401
