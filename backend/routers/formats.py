"""Telemetry formats the upload accepts, and the saved column mappings for other drones' CSV logs."""
from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from backend.state import _format_profiles
from drone_formats import describe_formats, inspect_format
from drone_formats.mapped_csv import FIELDS

router = APIRouter()


@router.get("/formats")
async def list_formats():
    return {
        "telemetry": describe_formats(),
        "mapping_fields": [{"id": f, "required": required} for f, (required, _) in FIELDS.items()],
    }


# Enough to recognise any format and show sample rows; the rest of a sample file is not needed.
INSPECT_BYTES = 1024 * 1024


@router.post("/formats/inspect")
async def inspect_sample(file: UploadFile = File(...)):
    """Say whether a sample file's format is new, already saved, or built in, without loading it."""
    raw = await file.read(INSPECT_BYTES)
    return await run_in_threadpool(inspect_format, file.filename or "", raw, _format_profiles.all())


@router.get("/formats/profiles")
async def list_profiles():
    return {"profiles": _format_profiles.all()}


class ProfileRequest(BaseModel):
    name: str = Field("", max_length=120)
    headers: list[str] = Field(..., max_length=500)
    mapping: dict[str, str]
    altitude_unit: str = "m"
    replaces: str | None = Field(None, max_length=64)


@router.post("/formats/profiles")
async def save_profile(req: ProfileRequest):
    try:
        profile = _format_profiles.add(req.name, req.headers, req.mapping, req.altitude_unit, req.replaces)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"profile": profile}


@router.delete("/formats/profiles/{profile_id}")
async def delete_profile(profile_id: str):
    if not _format_profiles.delete(profile_id):
        raise HTTPException(status_code=404, detail="Format profile not found.")
    return {"status": "ok"}
