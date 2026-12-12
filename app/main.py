from fastapi import FastAPI
from app.core.config import settings

app = FastAPI(
    title=settings.APP_NAME,
    description="A prescription drug-drug interaction analysis platform.",
    version=settings.APP_VERSION,
    debug=settings.DEBUG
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