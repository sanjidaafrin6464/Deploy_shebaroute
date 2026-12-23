import re
import secrets
from typing import Literal
from urllib.parse import urlsplit
from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, StrictStr, field_validator
from .labels import public_label
from .errors import ServiceError
from .services.appointments import DemoAppointments
from .services.demo_doctors import DemoDoctors
from .services.demo_booking import DemoBooking
from .services.places import PlacesService
from .services.demo_places import DemoPlacesService


class AppointmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doctor_id: StrictStr
    slot: StrictStr
    patient_name: StrictStr
    phone: StrictStr
    demo_acknowledged: Literal[True]
    # Optional: the patient chose to share their symptom summary with the hospital.
    share_summary: bool = False
    summary_en: StrictStr | None = None
    summary_bn: StrictStr | None = None
    suggested_specialty: StrictStr | None = None
    urgency: Literal["urgent", "caution", ""] | None = None

    @field_validator("summary_en", "summary_bn")
    @classmethod
    def summary_text(cls, value):
        if value is not None and len(value) > 2000:
            raise ValueError("The symptom summary is too long.")
        return value

    @field_validator("suggested_specialty")
    @classmethod
    def specialty_name(cls, value):
        if value is not None and len(value) > 60:
            raise ValueError("Invalid specialty.")
        return public_label(value)

    @field_validator("patient_name")
    @classmethod
    def name(cls, value):
        value = " ".join(value.split())
        if not 2 <= len(value) <= 80 or not value[0].isalpha() or any(ord(c) < 32 for c in value):
            raise ValueError("Enter a name of 2–80 characters, starting with a letter.")
        return value

    @field_validator("phone")
    @classmethod
    def phone_number(cls, value):
        value = value.replace(" ", "").replace("-", "")
        if not re.fullmatch(r"(?:\+?880|0)1[3-9][0-9]{8}", value):
            raise ValueError("Use a Bangladesh mobile number, for example 01XXXXXXXXX or +8801XXXXXXXXX.")
        # Digits only in CSV: avoids spreadsheet formulas beginning with '+'.
        return "0" + value[-10:]

    @field_validator("doctor_id", "slot")
    @classmethod
    def short_value(cls, value):
        if not 1 <= len(value) <= 100:
            raise ValueError("Invalid doctor or appointment slot.")
        return value


def install_discovery(app, settings):
    router = APIRouter(prefix="/api")
    doctors = DemoDoctors(settings.data_dir, settings.model_dir)
    if settings.model_provider == "hf":
        doctors.label_provider = app.state.models.labels
    if settings.appointments_mode == "demo":
        appointments = DemoBooking(doctors)
    elif settings.appointments_mode == "csv":
        appointments = DemoAppointments(settings.data_dir, doctors)
    elif settings.appointments_mode == "hf_dataset":
        from .services.hub_appointments import HubAppointments
        appointments = HubAppointments(settings.data_dir, doctors, settings.appointments_dataset, settings.appointments_token)
    else:
        raise ValueError("APPOINTMENTS_MODE must be demo, csv or hf_dataset.")
    # Real Google results when a key is set; fictional demo hospitals only if asked for and no key.
    if settings.google_places_api_key or not settings.places_demo:
        places = PlacesService(settings.google_places_api_key)
    else:
        places = DemoPlacesService(settings.data_dir)
    places_mode = "google" if settings.google_places_api_key else ("demo" if settings.places_demo else "off")
    app.state.demo_doctors, app.state.appointments, app.state.places = doctors, appointments, places

    def owner(request, response):
        # An unguessable per-browser bearer cookie; no public phone-number lookup.
        token = request.cookies.get("careroute_demo_session", "")
        if not re.fullmatch(r"[0-9a-f]{64}", token):
            token = secrets.token_hex(32)
            response.set_cookie("careroute_demo_session", token, httponly=True,
                                secure=settings.cookie_secure, samesite="lax", max_age=30*86400)
        return token

    def same_origin(request):
        origin = request.headers.get("origin")
        if request.headers.get("sec-fetch-site") == "cross-site" or (origin and urlsplit(origin).netloc != request.url.netloc):
            raise ServiceError("Submit demo requests from this website.", "invalid_origin", 403)

    @router.get("/public-config")
    def public_config():
        # Browser key is deliberately public and must be HTTP-referrer restricted.
        # The Places web-service key is never returned to the browser.
        return {"google_maps_browser_key": settings.google_maps_browser_key,
                "google_maps_map_id": settings.google_maps_map_id,
                "places_configured": places_mode != "off", "places_mode": places_mode,
                "appointment_mode": settings.appointments_mode,
                "demo_catalogue": doctors.health()}

    @router.get("/places/nearby")
    def nearby(latitude: float = Query(..., ge=-90, le=90, allow_inf_nan=False),
               longitude: float = Query(..., ge=-180, le=180, allow_inf_nan=False),
               radius_km: int = Query(5), specialty: str | None = Query(None, max_length=60)):
        if radius_km not in (2, 5, 10, 25):
            raise ServiceError("Choose a radius of 2, 5, 10 or 25 km.")
        return app.state.places.nearby(latitude, longitude, radius_km, public_label(specialty))

    @router.get("/places/locations")
    def locations(q: str = Query(..., min_length=3, max_length=160)):
        if len(q.strip()) < 3:
            raise ServiceError("Enter at least three characters for a location search.")
        return app.state.places.search_location(q.strip())

    @router.get("/places/{place_id}")
    def place_details(place_id: str):
        return app.state.places.details(place_id)

    @router.get("/demo/doctors")
    def doctor_list(specialty: str | None = Query(None, max_length=100)):
        return doctors.listing(public_label(specialty))

    @router.get("/demo/doctors/{doctor_id}")
    def doctor_details(doctor_id: str):
        return doctors.get(doctor_id)

    @router.get("/demo/doctors/{doctor_id}/availability")
    def availability(doctor_id: str):
        return appointments.availability(doctor_id)

    @router.post("/demo/appointments", status_code=201)
    def create_appointment(payload: AppointmentInput, request: Request, response: Response):
        same_origin(request)
        response.headers["Cache-Control"] = "no-store"
        if settings.appointments_mode == "demo":
            response.status_code = 200
            return appointments.create(payload.doctor_id, payload.slot, payload.patient_name, payload.phone, "")
        summary = None
        if payload.share_summary and (payload.summary_en or payload.summary_bn):
            specialty = payload.suggested_specialty if payload.suggested_specialty in doctors.labels else ""
            summary = {"english": payload.summary_en, "bangla": payload.summary_bn,
                       "specialty": specialty, "urgency": payload.urgency or ""}
        return appointments.create(payload.doctor_id, payload.slot, payload.patient_name,
                                   payload.phone, owner(request, response), summary)

    @router.get("/demo/appointments/my")
    def my_appointments(request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        if settings.appointments_mode == "demo":
            return appointments.mine("")
        return appointments.mine(owner(request, response))

    @router.post("/demo/appointments/{appointment_id}/cancel")
    def cancel_appointment(appointment_id: str, request: Request, response: Response):
        same_origin(request)
        return appointments.cancel(appointment_id, "" if settings.appointments_mode == "demo" else owner(request, response))

    # ---- Partner hospital inbox ----------------------------------------------------------
    def partner(request):
        if settings.appointments_mode == "demo":
            raise ServiceError("The partner inbox is disabled: demo requests are not saved or sent.", "demo_inbox_disabled", 503)
        expected = settings.partner_access_code
        if not expected:
            raise ServiceError("The partner inbox isn't set up on this server. Set PARTNER_ACCESS_CODE in .env.", "partner_not_configured", 503)
        given = request.headers.get("x-partner-code", "")
        if not secrets.compare_digest(given.encode(), expected.encode()):
            raise ServiceError("That access code isn't right.", "partner_unauthorized", 401)

    @router.get("/partner/requests")
    def partner_requests(request: Request):
        partner(request)
        return appointments.inbox()

    @router.post("/partner/requests/{appointment_id}/{decision}")
    def partner_decide(appointment_id: str, decision: Literal["confirm", "decline"], request: Request):
        same_origin(request)
        partner(request)
        return appointments.decide(appointment_id, decision)

    app.include_router(router)
