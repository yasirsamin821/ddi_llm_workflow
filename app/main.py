from fastapi import FastAPI
from app.core.config import settings
from sqlalchemy import text
from app.database.database import engine
from fastapi import Depends
from sqlalchemy.orm import Session
from sqlalchemy import text

from app.database.database import get_db

from app.routers import auth
from app.routers import prescriptions


app = FastAPI(
    title=settings.APP_NAME,
    description="A prescription drug-drug interaction analysis platform.",
    version=settings.APP_VERSION,
    debug=settings.DEBUG
)

app.include_router(auth.router)
app.include_router(prescriptions.router)
from fastapi.middleware.cors import CORSMiddleware

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"https://.*\.trycloudflare\.com",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
@app.get("/")
def root():
    return {
        "message": f"{settings.APP_NAME} is running"
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy"
    }

@app.get("/db-health")
def database_health():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        return {
            "status": "healthy",
            "database": "connected"
        }

    except Exception:
        return {
            "status": "unhealthy",
            "database": "disconnected"
        }

@app.get("/db-test")
def database_test(db: Session = Depends(get_db)):
    result = db.execute(text("SELECT version()"))

    return {
        "database": "connected",
        "version": result.scalar()
    }