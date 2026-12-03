from fastapi import APIRouter

from src.api import artifacts, auth, chat, cron_jobs, documents, settings, tasks

api_router = APIRouter()

api_router.include_router(artifacts.router, prefix="/artifacts", tags=["artifacts"])
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(chat.router, prefix="/chat", tags=["chat"])
api_router.include_router(cron_jobs.router, prefix="/cron-jobs", tags=["cron-jobs"])
api_router.include_router(documents.router, prefix="/documents", tags=["documents"])
api_router.include_router(settings.router, prefix="/settings", tags=["settings"])
api_router.include_router(tasks.router, prefix="/tasks", tags=["tasks"])
