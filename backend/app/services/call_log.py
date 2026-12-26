"""Where finished and running calls are kept for audit and for the health workers' review queue.

Follows APPOINTMENTS_MODE: demo keeps nothing, csv writes one JSON file per call under
DATA_DIR/calls, hf_dataset writes the same files to the PRIVATE appointments dataset when a
call ends. No audio is ever stored. Nothing is stored for a caller who did not agree.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path

from ..errors import ServiceError

CALL_ID = re.compile(r"call-[0-9a-f]{32}")


def record_of(state, reply=None) -> dict:
    return {"call_id": state.call_id, "started_at": round(state.started_at), "updated_at": round(time.time()),
            "phone": state.phone, "stage": state.stage, "outcome": state.outcome, "outcome_reason": state.outcome_reason,
            "summary_bn": state.bangla, "summary_en": state.english, "symptoms": state.symptoms,
            "danger_signs": state.danger_signs, "scores": state.scores, "specialty": state.specialty,
            "followups": state.followups, "booking": state.booking, "turns": state.turns, "planner": state.planner,
            "audit": state.audit, "reviewed_at": None, "last_reply": reply}


def for_review(record: dict) -> dict:
    out = {k: v for k, v in record.items() if k != "last_reply"}
    out["priority"] = "urgent" if record["outcome"] == "urgent" else "high" if record["danger_signs"] is None else "normal"
    return out


class NoCallLog:
    """Demo mode: like demo bookings, nothing is written."""
    keeps = False

    def save(self, state, reply=None):
        pass

    def load(self, call_id):
        return None

    def queue(self):
        raise ServiceError("The review queue is disabled: demo calls are not saved.", "demo_queue_disabled", 503)

    def mark_reviewed(self, call_id):
        return self.queue()


class FileCallLog:
    keeps = True

    def __init__(self, data_dir: Path):
        self.folder = data_dir / "calls"

    def _path(self, call_id):
        if not CALL_ID.fullmatch(call_id):
            raise ServiceError("Call not found.", "call_not_found", 404)
        return self.folder / f"{call_id}.json"

    def _write(self, record):
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self._path(record["call_id"])
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.folder, suffix=".tmp", delete=False) as out:
            json.dump(record, out, ensure_ascii=False, indent=1)
        os.replace(out.name, path)

    def save(self, state, reply=None):
        # Replaying an old token must not take an urgent call out of the review queue.
        before = self.load(state.call_id)
        if before and before["outcome"] == "urgent" and state.outcome != "urgent":
            return
        self._write(record_of(state, reply))

    def load(self, call_id):
        path = self._path(call_id)
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def _all(self):
        return [json.loads(p.read_text(encoding="utf-8")) for p in self.folder.glob("call-*.json")] if self.folder.is_dir() else []

    def queue(self):
        """Calls a person must look at: handed over or urgent, not yet reviewed. Urgent first."""
        rank = {"urgent": 0, "high": 1, "normal": 2}
        rows = [for_review(r) for r in self._all() if r["outcome"] in ("urgent", "handoff") and not r["reviewed_at"]]
        return {"calls": sorted(rows, key=lambda r: (rank[r["priority"]], r["started_at"]))}

    def mark_reviewed(self, call_id):
        record = self.load(call_id)
        if not record:
            raise ServiceError("Call not found.", "call_not_found", 404)
        record["reviewed_at"] = round(time.time())
        self._write(record)
        return {"call": for_review(record)}


class HubCallLog(FileCallLog):
    """One file per call in the private dataset that already holds the bookings (Vercel has no disk)."""

    def __init__(self, repo, token):
        self.repo, self.token = repo, token

    def _api(self):
        if not self.repo or not self.token:
            raise ServiceError("Call storage needs the private appointments dataset.", "call_storage_unconfigured", 503)
        from huggingface_hub import HfApi
        api = HfApi(token=self.token)
        if not api.repo_info(self.repo, repo_type="dataset").private:
            raise ServiceError("Call storage must be a PRIVATE dataset repository.", "private_storage_required", 503)
        return api

    def _write(self, record):
        path = self._path_in_repo(record["call_id"])
        self._api().upload_file(path_or_fileobj=json.dumps(record, ensure_ascii=False).encode(), path_in_repo=path,
                                repo_id=self.repo, repo_type="dataset", commit_message="Save call record")

    @staticmethod
    def _path_in_repo(call_id):
        if not CALL_ID.fullmatch(call_id):
            raise ServiceError("Call not found.", "call_not_found", 404)
        return f"calls/{call_id}.json"

    def save(self, state, reply=None):
        if state.outcome:  # one commit per call, not one per turn
            super().save(state, reply)

    def _download(self, path):
        from huggingface_hub import hf_hub_download
        with open(hf_hub_download(self.repo, path, repo_type="dataset", token=self.token,
                                  cache_dir=os.path.join(tempfile.gettempdir(), "shebaroute-private-calls")), encoding="utf-8") as stream:
            return json.load(stream)

    def load(self, call_id):
        from huggingface_hub.errors import EntryNotFoundError
        path = self._path_in_repo(call_id)
        self._api()
        try:
            return self._download(path)
        except EntryNotFoundError:
            return None

    def _all(self):
        return [self._download(p) for p in self._api().list_repo_files(self.repo, repo_type="dataset") if p.startswith("calls/call-")]


def call_log_from(settings):
    if settings.appointments_mode == "csv":
        return FileCallLog(settings.data_dir)
    if settings.appointments_mode == "hf_dataset":
        return HubCallLog(settings.appointments_dataset, settings.appointments_token)
    return NoCallLog()
