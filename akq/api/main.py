from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from akq.api.routers import reports, signals, strategies, timing
from akq.db.engine import get_engine

app = FastAPI(title="AkShare Quant Dashboard", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(strategies.router)
app.include_router(reports.router)
app.include_router(signals.router)
app.include_router(timing.router)


@app.get("/api/health")
def health() -> dict:
    db_ok = False
    db_error = None
    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db_ok = True
    except Exception as e:
        db_error = str(e)

    return {
        "status": "ok",
        "db_connected": db_ok,
        "db_error": db_error,
    }


def run() -> None:
    import uvicorn

    uvicorn.run("akq.api.main:app", host="127.0.0.1", port=8000, reload=True)


if __name__ == "__main__":
    run()
