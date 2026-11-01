from fastapi import FastAPI
from app.admin.routes import router as admin_router
from app.database import engine
from app.models import Base

app = FastAPI(title="Star Deals")

app.include_router(admin_router)

@app.on_event("startup")
async def startup():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

@app.get("/")
async def root():
    return {"message": "Star Deals API"}

@app.get("/health")
async def health():
    return {"status": "ok"}