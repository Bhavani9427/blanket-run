"""Shared pytest fixtures for Phase 0 unit tests."""

from __future__ import annotations

import os
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

os.environ.setdefault("AWS_DEFAULT_REGION", "ap-southeast-2")
os.environ.setdefault("AWS_REGION", "ap-southeast-2")
os.environ.setdefault("DONATIONS_TABLE", "blanket-run-dev-Donations")
os.environ.setdefault("CENTRE_INVENTORY_TABLE", "blanket-run-dev-CentreInventory")
os.environ.setdefault("SHELTER_REQUESTS_TABLE", "blanket-run-dev-ShelterRequests")
os.environ.setdefault("ALLOCATIONS_TABLE", "blanket-run-dev-Allocations")
os.environ.setdefault("IDEMPOTENCY_TABLE", "blanket-run-dev-IdempotencyKeys")
os.environ.setdefault("AUDIT_EVENTS_TABLE", "blanket-run-dev-AuditEvents")
os.environ.setdefault("PROOFS_BUCKET", "blanket-run-dev-proofs-test-ap-southeast-2")
os.environ.setdefault("ALERTS_TOPIC_ARN", "arn:aws:sns:ap-southeast-2:123456789012:alerts")
