from fastapi import FastAPI

from app.routers import sim, whatsapp

app = FastAPI(title="Context Edge core", version="0.1.0",
              description="Restaurant working prototype (Hospitality pack, simulated chain Kaveri Tiffin House)")
app.include_router(whatsapp.router)
app.include_router(sim.router)


@app.get("/health")
def health():
    return {"ok": True}
