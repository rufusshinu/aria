from contextlib import asynccontextmanager

from alembic import command
from alembic.config import Config
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import BACKEND, ROOT
from .routers import assistant, auth, planning


def migrate() -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    command.upgrade(cfg, "head")


@asynccontextmanager
async def lifespan(_: FastAPI):
    migrate()
    yield


app = FastAPI(title="ARIA API", version="0.5.0", lifespan=lifespan)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    # CSRF defence: state-changing API calls from a browser must come from this origin.
    origin = request.headers.get("origin")
    hosts = {request.headers.get("host"), request.headers.get("x-forwarded-host")}
    if request.method not in ("GET", "HEAD", "OPTIONS") and origin and origin.split("://")[-1] not in hosts:
        return JSONResponse({"detail": "Cross-origin request blocked"}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if not request.url.path.startswith(("/docs", "/openapi")):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
    response.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api") else "no-cache"
    return response


for module in (auth, assistant, planning):
    app.include_router(module.router)


@app.get("/api/health")
def health():
    return {"ok": True}


app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="web")
