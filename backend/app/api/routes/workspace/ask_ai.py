"""Ask AI 2.0 API routes — project-scoped chat, universal artifacts, and agent discovery."""
from __future__ import annotations

from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException

from app.ask_ai import context as ctx_mod
from app.ask_ai import engine, store
from app.ask_ai.schemas import AskAiChatRequest, AskAiChatResponse, SaveArtifactRequest
from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission
from app.workspace.store import ProjectNotFound, get_registry

router = APIRouter(prefix="/projects/{project_id}/ask-ai", tags=["Ask AI"])

_read = require_permission("audit:read")
_write = require_permission("audit:create")


def _uid(user: UserIdentity) -> str:
    return getattr(user, "user_id", None) or getattr(user, "email", None) or "system"


def _verify_project(user: UserIdentity, project_id: str) -> Dict[str, Any]:
    try:
        return get_registry().get_project(user.org_id, project_id)
    except ProjectNotFound:
        raise HTTPException(status_code=404, detail="Project not found.")


@router.get("/sessions")
def list_sessions(project_id: str, user: UserIdentity = Depends(_read)):
    _verify_project(user, project_id)
    return {"sessions": store.list_sessions(user.org_id, project_id, _uid(user))}


@router.post("/sessions")
def create_session(project_id: str, title: Optional[str] = None, user: UserIdentity = Depends(_write)):
    _verify_project(user, project_id)
    return store.create_session(user.org_id, project_id, _uid(user), title=title or "New Ask AI session")


@router.get("/sessions/{session_id}")
def get_session(project_id: str, session_id: str, user: UserIdentity = Depends(_read)):
    _verify_project(user, project_id)
    sess = store.get_session(user.org_id, project_id, _uid(user), session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found.")
    return sess


@router.delete("/sessions/{session_id}")
def delete_session(project_id: str, session_id: str, user: UserIdentity = Depends(_write)):
    _verify_project(user, project_id)
    if not store.delete_session(user.org_id, project_id, _uid(user), session_id):
        raise HTTPException(status_code=404, detail="Session not found.")
    return {"deleted": True}


@router.post("/chat", response_model=AskAiChatResponse)
async def ask_ai_chat(project_id: str, body: AskAiChatRequest, user: UserIdentity = Depends(_read)):
    _verify_project(user, project_id)
    return await engine.handle_chat(user.org_id, project_id, _uid(user), body)


@router.get("/artifacts")
def list_artifacts(project_id: str, user: UserIdentity = Depends(_read)):
    _verify_project(user, project_id)
    return {"artifacts": store.list_artifacts(user.org_id, project_id)}


@router.get("/artifacts/{artifact_id}")
def get_artifact(project_id: str, artifact_id: str, user: UserIdentity = Depends(_read)):
    _verify_project(user, project_id)
    art = store.get_artifact(user.org_id, project_id, artifact_id)
    if not art:
        raise HTTPException(status_code=404, detail="Artifact not found.")
    return art


@router.post("/artifacts")
def save_artifact(project_id: str, body: SaveArtifactRequest, user: UserIdentity = Depends(_write)):
    _verify_project(user, project_id)
    spec_dict = body.spec.model_dump()
    if body.title:
        spec_dict["title"] = body.title
    return store.save_artifact(
        user.org_id,
        project_id,
        _uid(user),
        spec_dict,
        artifact_id=body.spec.artifact_id,
    )


@router.post("/artifacts/{artifact_id}/refresh")
def refresh_artifact(project_id: str, artifact_id: str, user: UserIdentity = Depends(_write)):
    _verify_project(user, project_id)
    existing = store.get_artifact(user.org_id, project_id, artifact_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Artifact not found.")
    snapshot = ctx_mod.build_project_context(user.org_id, project_id)
    old_spec = existing["spec"]
    art_type = old_spec.get("type", "dashboard")
    intents = [f"{art_type}_creation"] if art_type in ("dashboard", "report", "roadmap") else ["dashboard_creation"]
    refreshed = engine.build_deterministic_artifact(
        snapshot,
        message=str((old_spec.get("provenance") or {}).get("instruction") or "Refresh artifact"),
        intents=intents,
        audience=str(old_spec.get("audience") or "executive"),
        existing_artifact_id=artifact_id,
        existing_version=int(existing.get("version") or 1),
    )
    refreshed.title = old_spec.get("title") or refreshed.title
    return store.save_artifact(user.org_id, project_id, _uid(user), refreshed.model_dump(), artifact_id=artifact_id)


@router.delete("/artifacts/{artifact_id}")
def delete_artifact(project_id: str, artifact_id: str, user: UserIdentity = Depends(_write)):
    _verify_project(user, project_id)
    if not store.delete_artifact(user.org_id, project_id, artifact_id):
        raise HTTPException(status_code=404, detail="Artifact not found.")
    return {"deleted": True}


@router.get("/agents")
def list_agents(project_id: str, user: UserIdentity = Depends(_read)):
    _verify_project(user, project_id)
    agents = ctx_mod.discover_specialist_agents()
    return {"count": len(agents), "agents": agents}
