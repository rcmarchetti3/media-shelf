import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.v1.router import api_v1_router
from app.config import settings
from app.database import async_session
from app.services.digital_copies import auto_request_loop
from app.services.recommendation_store import refresh_loop
from app.services.stuck_fix.mcp_server import fix_mcp, fix_mcp_app
from app.services.tuneshine_display import clear_loop


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(refresh_loop())
    tuneshine_task = asyncio.create_task(clear_loop())
    copies_task = asyncio.create_task(auto_request_loop())
    # The mounted MCP app's own lifespan never runs, so the host app starts its session manager
    async with fix_mcp.session_manager.run():
        yield
    task.cancel()
    tuneshine_task.cancel()
    copies_task.cancel()


app = FastAPI(title="MediaShelf", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_v1_router)
# Fix tools for a Claude Code run on the host (bearer token per investigation)
app.mount("/api/v1/fix-mcp", fix_mcp_app)


@app.get("/health")
async def health():
    async with async_session() as session:
        await session.execute(text("SELECT 1"))
    return {"status": "healthy"}


@app.get("/.well-known/apple-app-site-association")
async def apple_app_site_association():
    """Tells iOS which app may open this site's links and use its passkeys."""
    if not settings.APPLE_TEAM_ID:
        raise HTTPException(status_code=404, detail="Not set up")
    app_id = f"{settings.APPLE_TEAM_ID}.com.rcmarchetti.mediashelf"
    return {
        "applinks": {
            "details": [{"appIDs": [app_id], "components": [{"/": "/turntable"}, {"/": "/collection/*"}]}]
        },
        "webcredentials": {"apps": [app_id]},
    }
