"""Low-traffic hackathon CSV storage in a PRIVATE HF dataset repository.

Parent-commit checks reject concurrent writes. Local files/locks are not used
for durability and no contact data is put into the public inference Space.
"""
import csv
import io
import os
import threading
from .appointments import DemoAppointments, FIELDS, LEGACY_FIELDS
from ..errors import ServiceError


class HubAppointments(DemoAppointments):
    def __init__(self, data_dir, doctors, repo, token):
        self.doctors, self.repo, self.token = doctors, repo, token
        self.lock = threading.RLock()
        self.revision = None
        self.api = None

    def _configured(self):
        if not self.repo or not self.token:
            raise ServiceError("Demo bookings need a private appointment CSV repository configured on Vercel.", "appointment_storage_unconfigured", 503)
        if self.api is None:
            from huggingface_hub import HfApi
            self.api = HfApi(token=self.token)

    def _read(self):
        self._configured()
        from huggingface_hub import hf_hub_download
        from huggingface_hub.errors import EntryNotFoundError
        try:
            info = self.api.repo_info(self.repo, repo_type="dataset", revision="main")
            if not info.private:
                raise ServiceError("Appointment storage must be a PRIVATE dataset repository.", "private_storage_required", 503)
            self.revision = info.sha
            try:
                path = hf_hub_download(self.repo, "demo_appointments.csv", repo_type="dataset",
                    revision=info.sha, token=self.token,
                    cache_dir=os.path.join(os.environ.get("TMPDIR", "/tmp"), "shebaroute-private-csv"))
            except EntryNotFoundError:
                return []
            with open(path, encoding="utf-8", newline="") as stream:
                reader = csv.DictReader(stream)
                header, rows = reader.fieldnames, list(reader)
            if header not in (FIELDS, LEGACY_FIELDS):
                raise ServiceError("Appointment CSV has an unexpected header.", "appointment_storage_error", 503)
            return [{field: row.get(field, "") for field in FIELDS} for row in rows]
        except ServiceError:
            raise
        except Exception:
            raise ServiceError("Private appointment storage is unavailable. Check the Vercel dataset ID and write-token permissions.", "appointment_storage_error", 503) from None

    def _write(self, rows):
        self._configured()
        if not self.revision:
            raise ServiceError("Appointment snapshot must be loaded before saving.", "appointment_storage_error", 503)
        from huggingface_hub import CommitOperationAdd
        from huggingface_hub.errors import HfHubHTTPError
        text = io.StringIO(newline="")
        writer = csv.DictWriter(text, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
        try:
            result = self.api.create_commit(repo_id=self.repo, repo_type="dataset", revision="main",
                parent_commit=self.revision, commit_message="Update demo appointment CSV",
                operations=[CommitOperationAdd(path_in_repo="demo_appointments.csv",
                                              path_or_fileobj=text.getvalue().encode("utf-8"))])
            self.revision = result.oid
        except HfHubHTTPError as exc:
            if exc.response is not None and exc.response.status_code in (409, 412):
                raise ServiceError("Appointment data changed while saving. Refresh availability and retry.", "storage_conflict", 409) from None
            raise ServiceError("Could not save the appointment CSV. Please retry.", "appointment_storage_error", 503) from None
        except Exception:
            raise ServiceError("Could not save the appointment CSV. Please retry.", "appointment_storage_error", 503) from None
