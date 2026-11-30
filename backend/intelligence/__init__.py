"""
AgentDesk Phase A.3 — Evidence-Driven B2B Lead Intelligence Engine.

Provides modular, strictly grounded lead intelligence capabilities for international
software agency acquisition across USA, UK, Canada, Australia, and Germany:
- Company identity & legitimacy verification
- Website availability, TLS & business activity inspection
- Deterministic technology stack detection
- Business model & 6-service agency fit classification
- Public decision-maker & contact extraction with DNS MX verification
- Evidence-linked pain-point & buying-signal detection
- Explainable 100-point scoring with separate confidence score
- Cross-job canonical company identity resolution & duplicate review
- Structured, timestamped Lead Intelligence Reports (JSON / Markdown / CSV)
"""

from .markets import TARGET_MARKETS, TARGET_SERVICES
from .migrations import apply_intelligence_migrations, LATEST_MIGRATION_VERSION

__all__ = [
    "TARGET_MARKETS",
    "TARGET_SERVICES",
    "apply_intelligence_migrations",
    "LATEST_MIGRATION_VERSION",
]

