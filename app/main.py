import asyncio
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from app.api.v1.router import api_router
from app.api.v1.websocket import ws_manager
from app.api.v1.endpoints import orchestrator
from app.application.auth_service import auth_service, SESSION_COOKIE_NAME
from app.domain.enums import UserRole
from app.infrastructure.persistence.database import init_db
from app.core.config import settings
from app.core.logging import logger

DASHBOARD_DIR = Path(__file__).resolve().parent / "dashboard"
STATIC_DIR = DASHBOARD_DIR / "static"

# Background monitoring loop
async def monitoring_worker():
    logger.info("Background monitoring worker started.")
    while True:
        try:
            if not orchestrator.background_paused:
                summary = await asyncio.to_thread(orchestrator.run_monitoring_cycle)
                await ws_manager.broadcast({
                    "event": "CYCLE_COMPLETED",
                    "summary": summary
                })
        except Exception as e:
            logger.error(f"Error in background monitoring loop: {e}")
        await asyncio.sleep(settings.monitoring_interval)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info(f"Starting {settings.system_name} v{settings.version}")
    init_db()
    # Run initial cycle
    orchestrator.run_monitoring_cycle()
    # Spawn background monitoring task
    task = asyncio.create_task(monitoring_worker())
    yield
    # Shutdown
    task.cancel()
    logger.info("System shutdown complete.")

app = FastAPI(
    title=settings.system_name,
    version=settings.version,
    description="Real-time Network Monitoring, Fault Detection, Incident Correlation and Self-Healing Recovery System",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# =========================================================================
# SESSION AUTHENTICATION & RBAC MIDDLEWARE
# =========================================================================
PUBLIC_PATHS = {
    "/login",
    "/api/v1/auth/login",
    "/api/v1/auth/logout",
    "/api/v1/auth/me",
    "/docs",
    "/redoc",
    "/openapi.json",
}

@app.middleware("http")
async def session_rbac_middleware(request: Request, call_next):
    path = request.url.path

    if path in PUBLIC_PATHS or path.startswith("/static"):
        return await call_next(request)

    token = request.cookies.get(SESSION_COOKIE_NAME)
    user = auth_service.verify_session_token(token)

    if path == "/":
        if not user:
            return RedirectResponse(url="/login", status_code=302)
        request.state.user = user
        return await call_next(request)

    if path.startswith("/api/v1"):
        if not user:
            return JSONResponse({"detail": "Authentication required"}, status_code=401)

        is_mutating = request.method in ("POST", "PUT", "PATCH", "DELETE")
        is_admin_only = path in ("/api/v1/auth/audit", "/api/v1/config/smtp", "/api/v1/documentation/export")
        if (is_mutating or is_admin_only) and user.get("role") != UserRole.NOC_ADMIN.value:
            auth_service.record_audit_event(
                user.get("username", "unknown"),
                user.get("role", ""),
                "RBAC_DENIED",
                f"{request.method} {path}",
            )
            return JSONResponse(
                {"detail": "NOC_ADMIN privileges required for this action"},
                status_code=403,
            )

        request.state.user = user

    return await call_next(request)

# API routes
app.include_router(api_router, prefix="/api")

# Static assets
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# WebSocket (requires authenticated session cookie)
@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    token = websocket.cookies.get(SESSION_COOKIE_NAME)
    user = auth_service.verify_session_token(token)
    if not user:
        await websocket.close(code=1008)
        return

    await ws_manager.connect(websocket)
    try:
        while True:
            # Keep-alive receive
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)

# Login Page
@app.get("/login")
def serve_login_page(request: Request):
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if auth_service.verify_session_token(token):
        return RedirectResponse(url="/", status_code=302)
    login_file = DASHBOARD_DIR / "login.html"
    if login_file.exists():
        return FileResponse(str(login_file), headers={"Cache-Control": "no-store"})
    return JSONResponse({"detail": "Login page not found"}, status_code=404)

# Dashboard UI root
@app.get("/")
def serve_dashboard():
    index_file = DASHBOARD_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file), headers={"Cache-Control": "no-store"})
    return {"message": f"{settings.system_name} v{settings.version} API is online. Access /docs for swagger."}

