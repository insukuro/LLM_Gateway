from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from app.core.logging import get_logger
from app.domain.blacklist import Blacklist

log = get_logger(__name__)


def load_blacklist(path: Path) -> Blacklist:
    """Load blacklist terms from YAML.

    Expected format:
        counterparties:
          - "ООО Ромашка"
          - "ИП Иванов"

    Missing file or malformed data → empty blacklist (log a warning).
    """
    if not path.exists():
        log.warning("blacklist file not found: %s — using empty blacklist", path)
        return Blacklist.empty()

    raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    if raw is None:
        return Blacklist.empty()
    if not isinstance(raw, dict):
        log.warning("blacklist root is not a mapping: %s", type(raw).__name__)
        return Blacklist.empty()

    terms_raw = raw.get("counterparties", [])
    if not isinstance(terms_raw, list):
        log.warning("blacklist 'counterparties' is not a list")
        return Blacklist.empty()

    terms = [str(t) for t in terms_raw if t is not None and str(t).strip()]
    blacklist = Blacklist.from_terms(terms)
    log.info("blacklist loaded: %d terms from %s", len(blacklist.patterns), path)
    return blacklist