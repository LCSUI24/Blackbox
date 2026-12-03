import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import APIRouter, FastAPI

from api.bootstrap import bootstrap_project, validate_bootstrap_key
from api.clock import Clock, SystemClock
from api.config import Settings
from api.database import make_engine, make_sessionmaker
from api.errors import install_error_handlers
from api.ingestion import router as ingestion_router
from api.investigation import router as investigation_router
from api.limits import RateLimiter
from api.reads import router as reads_router
from api.retention import run_hourly

# No project-creation route (R11.13).
api_v1 = APIRouter(prefix="/api/v1")
api_v1.include_router(ingestion_router)
api_v1.include_router(reads_router)
api_v1.include_router(investigation_router)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings()  # read at startup so env changes before start apply
    validate_bootstrap_key(settings)  # refuse to start before touching the DB
    app.state.settings = settings
    engine = make_engine(settings.database_url)
    try:
        app.state.engine = engine
        app.state.sessionmaker = make_sessionmaker(engine)
        await bootstrap_project(settings, app.state.sessionmaker)
        purger = None
        if settings.retention_enabled:
            purger = asyncio.create_task(
                run_hourly(
                    app.state.sessionmaker,
                    app.state.clock,
                    settings.retention_interval_s,
                )
            )
        try:
            yield
        finally:
            if purger is not None:
                purger.cancel()
                with suppress(asyncio.CancelledError):
                    await purger
    finally:
        await engine.dispose()


def create_app(clock: Clock | None = None) -> FastAPI:
    app = FastAPI(title="BlackBox API", lifespan=lifespan)
    app.state.clock = clock or SystemClock()
    app.state.rate_limiter = RateLimiter(clock=app.state.clock)
    app.state.replay_lock = asyncio.Lock()  # one verification in flight per process
    app.state.llm_slot = asyncio.Semaphore(1)  # one model call in flight per process
    app.state.llm_transport = None  # tests inject httpx.MockTransport
    install_error_handlers(app)
    app.include_router(api_v1)
    return app


app = create_app()
