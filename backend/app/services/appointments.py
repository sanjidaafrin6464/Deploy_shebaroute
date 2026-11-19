"""Local single-host CSV persistence; cross-process lock + atomic replacement."""
import csv
import hashlib
import os
import tempfile
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from filelock import FileLock, Timeout
from ..errors import ServiceError

TZ = ZoneInfo("Asia/Dhaka")
NOTICE = "DEMO APPOINTMENT ONLY. This request is not sent to a real doctor or hospital."
LEGACY_FIELDS = ["appointment_id", "owner_hash", "doctor_id", "doctor_name", "specialty", "slot",
                 "patient_name", "phone", "status", "created_at", "updated_at", "demo_notice"]
# Partner-inbox columns. The symptom summary is stored only when the patient ticks consent.
FIELDS = LEGACY_FIELDS + ["hospital", "shared_summary", "summary_en", "summary_bn", "suggested_specialty", "urgency"]
DECISIONS = {"confirm": "confirmed", "decline": "declined"}


def cell(value, limit=2000):
    """Plain text for the CSV: trimmed, no control characters, never read as a spreadsheet formula."""
    value = "".join(c for c in str(value or "") if c >= " " or c == "\n").strip()[:limit]
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value


class DemoAppointments:
    def __init__(self, data_dir, doctors):
        self.path = data_dir / "demo_appointments.csv"
        self.lock = FileLock(str(self.path) + ".lock", timeout=10)
        self.doctors = doctors
        data_dir.mkdir(parents=True, exist_ok=True)
        with self.lock:
            if not self.path.exists():
                self._write([])

    def _read(self):
        with self.path.open(encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream)
            header = reader.fieldnames or []
            rows = list(reader)
        if header == FIELDS:
            return rows
        if header == LEGACY_FIELDS:
            # Older file from before the partner inbox: add the new columns, empty.
            rows = [{**row, **{field: "" for field in FIELDS if field not in row}} for row in rows]
            self._write(rows)
            return rows
        raise ServiceError("Appointment CSV has an unexpected header. Restore the original file before booking.", "appointment_storage_error", 503)

    def _write(self, rows):
        name = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", newline="", encoding="utf-8", dir=self.path.parent, delete=False) as stream:
                name = stream.name
                writer = csv.DictWriter(stream, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerows(rows)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.path)
        finally:
            if name and os.path.exists(name):
                os.unlink(name)

    @staticmethod
    def owner_hash(token):
        return hashlib.sha256(token.encode()).hexdigest()

    @staticmethod
    def slots(doctor):
        now = datetime.now(TZ)
        result = []
        for offset in range(1, 15):
            day = now.date() + timedelta(days=offset)
            if day.weekday() in doctor["availability"]["weekdays"]:
                result.extend(f"{day.isoformat()}T{time}:00+06:00" for time in doctor["availability"]["times"])
        return result

    def availability(self, doctor_id):
        doctor = self.doctors.get(doctor_id)
        try:
            with self.lock:
                booked = {r["slot"] for r in self._read() if r["doctor_id"] == doctor_id and r["status"] != "cancelled"}
        except Timeout:
            raise ServiceError("Appointment storage is busy. Please retry.", "storage_busy", 503) from None
        return {"doctor_id": doctor_id, "timezone": "Asia/Dhaka", "is_demo": True,
                "slots": [{"starts_at": slot, "available": slot not in booked} for slot in self.slots(doctor)], "notice": NOTICE}

    @staticmethod
    def public(row):
        return {key: value for key, value in row.items() if key != "owner_hash"}

    def create(self, doctor_id, slot, patient_name, phone, owner, summary=None):
        doctor = self.doctors.get(doctor_id)
        if slot not in self.slots(doctor):
            raise ServiceError("Choose an offered future slot within the next 14 days.", "invalid_slot")
        try:
            with self.lock:
                rows = self._read()
                if any(r["doctor_id"] == doctor_id and r["slot"] == slot and r["status"] != "cancelled" for r in rows):
                    raise ServiceError("This demo slot has just been requested. Choose another time.", "slot_unavailable", 409)
                stamp = datetime.now(TZ).isoformat(timespec="seconds")
                row = {"appointment_id": "demo-appt-" + uuid.uuid4().hex,
                       "owner_hash": self.owner_hash(owner), "doctor_id": doctor_id,
                       "doctor_name": doctor["doctor_name"], "specialty": doctor["specialty"], "slot": slot,
                       "patient_name": patient_name, "phone": phone, "status": "requested",
                       "created_at": stamp, "updated_at": stamp, "demo_notice": NOTICE,
                       "hospital": doctor.get("fictional_hospital_name", ""), "shared_summary": "no",
                       "summary_en": "", "summary_bn": "", "suggested_specialty": "", "urgency": ""}
                if summary:
                    row.update({"shared_summary": "yes", "summary_en": cell(summary.get("english")),
                                "summary_bn": cell(summary.get("bangla")),
                                "suggested_specialty": cell(summary.get("specialty"), 60),
                                "urgency": cell(summary.get("urgency"), 10)})
                rows.append(row)
                self._write(rows)
                return {"appointment": self.public(row), "is_demo": True, "notice": NOTICE}
        except Timeout:
            raise ServiceError("Appointment storage is busy. Please retry.", "storage_busy", 503) from None

    def mine(self, owner):
        try:
            with self.lock:
                rows = self._read()
        except Timeout:
            raise ServiceError("Appointment storage is busy. Please retry.", "storage_busy", 503) from None
        identity = self.owner_hash(owner)
        return {"appointments": [self.public(r) for r in reversed(rows) if r["owner_hash"] == identity],
                "is_demo": True, "notice": NOTICE}

    def cancel(self, appointment_id, owner):
        try:
            with self.lock:
                rows = self._read()
                for row in rows:
                    if row["appointment_id"] == appointment_id and row["owner_hash"] == self.owner_hash(owner):
                        row["status"] = "cancelled"
                        row["updated_at"] = datetime.now(TZ).isoformat(timespec="seconds")
                        self._write(rows)
                        return {"appointment": self.public(row), "notice": NOTICE}
                raise ServiceError("Appointment not found in this browser's demo session.", "appointment_not_found", 404)
        except Timeout:
            raise ServiceError("Appointment storage is busy. Please retry.", "storage_busy", 503) from None

    # ---- Partner hospital inbox -------------------------------------------------------
    @staticmethod
    def for_partner(row):
        """What a partner hospital may see. The symptom summary only when the patient shared it."""
        shared = row.get("shared_summary") == "yes"
        keep = ["appointment_id", "doctor_name", "specialty", "slot", "patient_name", "phone", "status",
                "created_at", "updated_at", "hospital"]
        result = {key: row.get(key, "") for key in keep}
        result.update({"shared_summary": shared, "summary_en": row.get("summary_en", "") if shared else "",
                       "summary_bn": row.get("summary_bn", "") if shared else "",
                       "suggested_specialty": row.get("suggested_specialty", "") if shared else "",
                       "urgency": row.get("urgency", "") if shared else ""})
        return result

    def inbox(self):
        try:
            with self.lock:
                rows = self._read()
        except Timeout:
            raise ServiceError("Appointment storage is busy. Please retry.", "storage_busy", 503) from None
        now = datetime.now(TZ)
        def when(row):
            try:
                return datetime.fromisoformat(row.get("updated_at") or row.get("created_at"))
            except ValueError:
                return now
        items = [self.for_partner(r) for r in reversed(rows)]
        return {
            "requests": items,
            "counts": {
                "new": sum(r["status"] == "requested" for r in rows),
                "urgent": sum(r["status"] == "requested" and r.get("urgency") == "urgent" and r.get("shared_summary") == "yes" for r in rows),
                "confirmed_week": sum(r["status"] == "confirmed" and now - when(r) <= timedelta(days=7) for r in rows),
            },
            "is_demo": True, "notice": "Demo partner inbox. Doctors and hospitals are fictional.",
        }

    def decide(self, appointment_id, decision):
        status = DECISIONS.get(decision)
        if not status:
            raise ServiceError("Choose confirm or decline.", "invalid_decision")
        try:
            with self.lock:
                rows = self._read()
                for row in rows:
                    if row["appointment_id"] == appointment_id:
                        if row["status"] == "cancelled":
                            raise ServiceError("The patient cancelled this request.", "appointment_cancelled", 409)
                        row["status"] = status
                        row["updated_at"] = datetime.now(TZ).isoformat(timespec="seconds")
                        self._write(rows)
                        return {"request": self.for_partner(row)}
                raise ServiceError("Request not found.", "appointment_not_found", 404)
        except Timeout:
            raise ServiceError("Appointment storage is busy. Please retry.", "storage_busy", 503) from None
