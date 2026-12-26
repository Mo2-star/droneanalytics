"""Local API for the guided mission assistant. No live-command endpoints."""
from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

from backend.services.mission_agent import Language, Requirements, compare, match_intent
from backend.state import _missions

router = APIRouter(prefix="/mission_agent", tags=["mission agent"])


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=500)
    language: Language = "en"


class CompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    mission_id: str = Field(min_length=1, max_length=512)
    requirements: Requirements
    altitude_reference_confirmed: bool = False


@router.post("/chat")
async def chat(req: ChatRequest):
    return {"intent": match_intent(req.message, req.language), "mode": "local_rules"}


@router.post("/compare")
async def compare_log(req: CompareRequest):
    rows = _missions.get(req.mission_id)
    if rows is None:
        raise HTTPException(404, "Selected telemetry mission not found.")
    if not rows:
        raise HTTPException(422, "Selected telemetry mission has no recorded samples.")
    if not any(getattr(req.requirements, key) is not None for key in
               ("max_altitude_m", "max_speed_m_s", "min_battery_pct", "min_signal_pct")):
        raise HTTPException(422, "Define at least one numeric requirement.")
    result = await run_in_threadpool(compare, req.requirements, list(rows),
                                    req.altitude_reference_confirmed)
    return {"mission_id": req.mission_id, "requirements": req.requirements.model_dump(),
            "altitude_reference_confirmed": req.altitude_reference_confirmed, **result}
