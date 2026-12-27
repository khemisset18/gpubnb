"""Durable, fail-closed resumption of the local-release acknowledgement."""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .compute_rental_lifecycle import ComputeCleanupEvidence
from .storage import config_dir

_MAX_RECEIPTS = 32


@dataclass(frozen=True)
class ComputeReleaseRecord:
    evidence: ComputeCleanupEvidence
    local_claim_released: bool


class ComputeReleaseJournal:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (config_dir() / "compute-release-journal-v1.json")

    def get(self, session_id: str) -> ComputeReleaseRecord | None:
        return self._load().get(session_id)

    def records(self) -> dict[str, ComputeReleaseRecord]:
        return self._load()

    def put(self, receipt: ComputeReleaseRecord) -> None:
        records = self._load()
        sid = receipt.evidence.session_id
        existing = records.get(sid)
        if existing and (existing.evidence != receipt.evidence
                         or (existing.local_claim_released and not receipt.local_claim_released)):
            raise RuntimeError("compute_release_journal_conflict")
        records[sid] = receipt
        if len(records) > _MAX_RECEIPTS:
            raise RuntimeError("compute_release_journal_full")
        self._save(records)

    def supersede(self, receipt: ComputeReleaseRecord) -> None:
        """Replace evidence taken under an expired lease, never a done release."""
        records = self._load()
        existing = records.get(receipt.evidence.session_id)
        if existing is None or existing.local_claim_released or receipt.local_claim_released:
            raise RuntimeError("compute_release_journal_conflict")
        records[receipt.evidence.session_id] = receipt
        self._save(records)

    def remove(self, receipt: ComputeReleaseRecord) -> None:
        records = self._load()
        if records.get(receipt.evidence.session_id) != receipt or not receipt.local_claim_released:
            raise RuntimeError("compute_release_journal_conflict")
        del records[receipt.evidence.session_id]
        self._save(records)

    def _load(self) -> dict[str, ComputeReleaseRecord]:
        try:
            if self.path.stat().st_size > 64_000:
                raise RuntimeError("compute_release_journal_invalid")
            payload = json.loads(self.path.read_bytes())
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            raise RuntimeError("compute_release_journal_invalid") from None
        if (not isinstance(payload, dict) or payload.get("schemaVersion") != 1
                or not isinstance(payload.get("sessions"), dict) or len(payload["sessions"]) > _MAX_RECEIPTS):
            raise RuntimeError("compute_release_journal_invalid")
        records = {}
        for sid, item in payload["sessions"].items():
            if not isinstance(item, dict):
                raise RuntimeError("compute_release_journal_invalid")
            text_fields = ("resourceId", "holderId", "leaseId", "fencingToken")
            if (item.get("sessionId") != sid or not 1 <= len(sid) <= 128
                    or any(not isinstance(item.get(name), str) or not 1 <= len(item[name]) <= 200 for name in text_fields)
                    or any(item.get(name) is not True for name in ("runtimeAbsent", "sessionStorageAbsent", "gpuQuiescent"))
                    or type(item.get("localClaimReleased")) is not bool):
                raise RuntimeError("compute_release_journal_invalid")
            records[sid] = ComputeReleaseRecord(ComputeCleanupEvidence(
                sid, item["resourceId"], item["holderId"], item["leaseId"], item["fencingToken"],
                True, True, True,
            ), item["localClaimReleased"])
        return records

    def _save(self, records: dict[str, ComputeReleaseRecord]) -> None:
        encoded = json.dumps({
            "schemaVersion": 1,
            "sessions": {sid: {**record.evidence.to_payload(), "localClaimReleased": record.local_claim_released}
                         for sid, record in records.items()},
        }, separators=(",", ":"), sort_keys=True).encode("utf-8")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".compute-release-", dir=self.path.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp_name, self.path)
            if os.name == "posix":
                directory = os.open(self.path.parent, os.O_RDONLY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
        finally:
            Path(tmp_name).unlink(missing_ok=True)
