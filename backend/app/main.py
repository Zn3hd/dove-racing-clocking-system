"""Prototype calculation endpoints; not an official clocking service."""
import logging
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from .calculations import distance_meters, speed_mpm, convert_speed
from .database import get_engine

from .routers.clubs import router as clubs_router
from .routers.races import router as races_router
from .routers.entries import router as entries_router
from .routers.auth import router as auth_router
from .routers.first_admin import router as first_admin_router
from .routers.participants import router as participants_router
from .routers.clocking import router as clocking_router
from .routers.results_preview import router as results_preview_router
from .routers.finalization import router as finalization_router
from .routers.guest_verification import router as guest_verification_router
from .routers.device_gateway import router as device_gateway_router
from .routers.clocking_sources import router as clocking_sources_router
from .routers.manual_clocking import router as manual_clocking_router
from .routers.sms_clocking import router as sms_clocking_router
from .routers.messenger_clocking import router as messenger_clocking_router
from .routers.member_dashboard import router as member_dashboard_router
from .routers.reader_enrollment import router as reader_enrollment_router
from .routers.race_map import router as race_map_router
from .routers.qr_claims import router as qr_claims_router
from .routers.rings import router as rings_router
from .routers.feed_messages import router as feed_messages_router
from .routers.join_requests import router as join_requests_router
from .routers.about import router as about_router
from .version import VERSION

from .logging_config import configure_logging, request_line

log = configure_logging()

app = FastAPI(title="Pigeon Racing Clocking System API", version=VERSION)
log.info("startup api_version=%s env=%s", app.version, os.getenv("APP_ENV", "development"))

# Same-origin dashboard: no cross-origin token transmission or frontend build.
app.mount("/dashboard", StaticFiles(directory=Path(__file__).resolve().parents[1] / "dashboard", html=True), name="dashboard")


@app.middleware("http")
async def dashboard_headers(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith(('/auth','/clocking','/races','/participants','/lofts','/pigeons','/devices','/clubs','/member','/rings','/registration-requests','/messages')):
        response.headers['Cache-Control'] = 'no-store'
    if request.url.path.startswith("/dashboard"):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; img-src 'self' blob: https://tile.openstreetmap.org; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "geolocation=(self), camera=(self), microphone=()"
        response.headers["Cache-Control"] = "no-store"
    return response


@app.middleware("http")
async def request_logging(request, call_next):
    # Registered last, so it wraps every other middleware and sees final statuses.
    started = time.perf_counter()
    path = request.url.path  # Never request.url: the query string may carry secrets.
    try:
        response = await call_next(request)
    except Exception:
        log.exception(request_line(request.method, path, 500,
                                   (time.perf_counter() - started) * 1000))
        raise
    duration = (time.perf_counter() - started) * 1000
    status = response.status_code
    if status >= 500:
        level = logging.ERROR
    elif status >= 400:
        level = logging.WARNING
    elif path.startswith("/dashboard"):
        level = logging.DEBUG  # Static assets would otherwise flood the log.
    else:
        level = logging.INFO
    log.log(level, request_line(request.method, path, status, duration))
    return response


@app.get("/", include_in_schema=False)
def dashboard_home():
    return RedirectResponse("/dashboard/")

class FlightCalculation(BaseModel):
    release_latitude: float = Field(ge=-90, le=90)
    release_longitude: float = Field(ge=-180, le=180)
    loft_latitude: float = Field(ge=-90, le=90)
    loft_longitude: float = Field(ge=-180, le=180)
    release_at: datetime
    arrival_at: datetime
    minimum_speed_mpm: float = Field(default=500, ge=0)
    display_unit: Literal["m/min", "m/s", "km/h"] = "m/min"

@app.get("/health")
def health():
    return {"status": "ok", "mode": "development", "version": VERSION, "official_clocking_enabled": False}

@app.get("/health/ready")
def health_ready():
    """For uptime monitors and the race-day keep-alive. Unlike /health it reaches the database,
    so pinging it keeps both the web service and a free (auto-pausing) database awake: arrival
    time is the server receipt time, and a cold start would stamp the first birds late."""
    no_store = {"Cache-Control": "no-store"}
    started = time.perf_counter()
    try:
        with get_engine().connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as exc:  # Any failure means "not ready"; never echo connection details.
        log.warning("health_ready database_unavailable error=%s", type(exc).__name__)
        return JSONResponse(status_code=503, headers=no_store, content={
            "status": "unavailable", "database": "unavailable", "official_clocking_enabled": False})
    return JSONResponse(headers=no_store, content={
        "status": "ok", "database": "ok", "version": VERSION, "official_clocking_enabled": False,
        "database_ms": round((time.perf_counter() - started) * 1000, 1)})

@app.post("/calculations/flight")
def calculate_flight(payload: FlightCalculation):
    try:
        distance = distance_meters(payload.release_latitude, payload.release_longitude,
                                   payload.loft_latitude, payload.loft_longitude)
        velocity = speed_mpm(distance, payload.release_at, payload.arrival_at)
        return {
            "distance_meters": round(distance, 3),
            "flight_duration_seconds": (payload.arrival_at - payload.release_at).total_seconds(),
            "speed_mpm": round(velocity, 4),
            "display_speed": round(convert_speed(velocity, payload.display_unit), 4),
            "display_unit": payload.display_unit,
            "qualifies_minimum_speed": velocity >= payload.minimum_speed_mpm,
            "note": "Simulation only; not a verified race result"
        }
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


app.include_router(clubs_router)
app.include_router(reader_enrollment_router)
app.include_router(races_router)
app.include_router(entries_router)
app.include_router(auth_router)
app.include_router(first_admin_router)
app.include_router(participants_router)
app.include_router(clocking_router)
app.include_router(results_preview_router)
app.include_router(finalization_router)
app.include_router(guest_verification_router)
app.include_router(device_gateway_router)
app.include_router(clocking_sources_router)
app.include_router(manual_clocking_router)
app.include_router(sms_clocking_router)
app.include_router(messenger_clocking_router)

app.include_router(member_dashboard_router)
app.include_router(race_map_router)
app.include_router(qr_claims_router)
app.include_router(rings_router)
app.include_router(feed_messages_router)
app.include_router(join_requests_router)
app.include_router(about_router)
