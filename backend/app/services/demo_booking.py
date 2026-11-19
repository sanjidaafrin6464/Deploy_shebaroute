"""Read-only schedules and a stateless appointment demonstration.

No files, cookies, database records or provider messages are created here.
"""
from ..errors import ServiceError
from .appointments import DemoAppointments, NOTICE


class DemoBooking:
    mode = "demo"

    def __init__(self, doctors):
        self.doctors = doctors

    @staticmethod
    def metadata():
        return {"is_demo": True, "persisted": False, "sent_to_provider": False,
                "slots_reserved": False, "notice": NOTICE,
                "message": "Demo only. Nothing is saved or sent. Times are illustrative and are not reserved."}

    def availability(self, doctor_id):
        doctor = self.doctors.get(doctor_id)
        return {**self.metadata(), "doctor_id": doctor_id, "timezone": "Asia/Dhaka",
                "slots": [{"starts_at": slot, "available": True} for slot in DemoAppointments.slots(doctor)]}

    def create(self, doctor_id, slot, patient_name, phone, owner, summary=None):
        # Patient fields are validated by the API, then discarded. Never echo them.
        doctor = self.doctors.get(doctor_id)
        if slot not in DemoAppointments.slots(doctor):
            raise ServiceError("Choose an offered future demo slot within the next 14 days.", "invalid_slot")
        return {**self.metadata(), "appointment": {
            "doctor_id": doctor_id, "doctor_name": doctor["doctor_name"],
            "specialty": doctor["specialty"], "hospital": doctor["fictional_hospital_name"],
            "slot": slot, "status": "demo_only", "demo_notice": NOTICE}}

    def mine(self, owner):
        return {**self.metadata(), "appointments": []}

    def cancel(self, appointment_id, owner):
        raise ServiceError("Demo requests are not saved and cannot be cancelled or retrieved.", "appointment_not_stored", 404)

    def inbox(self):
        raise ServiceError("The partner inbox is disabled: demo requests are not saved or sent.", "demo_inbox_disabled", 503)

    def decide(self, appointment_id, decision):
        return self.inbox()
