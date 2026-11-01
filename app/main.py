from fastapi import FastAPI

app = FastAPI(title="Star Deals")

@app.get("/")
async def root():
    return {"message": "Star Deals API"}

@app.get("/health")
async def health():
    return {"status": "ok"}