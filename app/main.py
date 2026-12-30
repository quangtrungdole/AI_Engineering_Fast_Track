"""FastAPI application entry point."""

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.admin import router as admin_router
from app.analyze_meeting import router as meeting_router
from app.chat import router as chat_router
from app.rag import router as retrieval_router
from app.reports import router as reports_router
from app.services.auth import router as auth_router

app = FastAPI(title="AI Engineering Fast-Track API")
app.include_router(meeting_router)
app.include_router(retrieval_router)
app.include_router(auth_router)
app.include_router(reports_router)
app.include_router(chat_router)
app.include_router(admin_router)
app.mount("/view", StaticFiles(directory=Path(__file__).parent / "view", html=True), name="view")
app.mount("/ui", StaticFiles(directory=Path(__file__).parent / "view", html=True), name="legacy-ui")


@app.get("/", include_in_schema=False)
def home():
    from fastapi.responses import RedirectResponse

    return RedirectResponse("/view/chat.html")


@app.get("/version", include_in_schema=False)
def version():
    return {"version": os.getenv("APP_VERSION", "dev")}
