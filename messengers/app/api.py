from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

from app import storage


@asynccontextmanager
async def lifespan(app: FastAPI):
    storage.init_db()
    yield


app = FastAPI(lifespan=lifespan)


class PinRequest(BaseModel):
    platform: Literal["telegram", "max"]


def identity(request: Request):
    user = request.headers.get("x-user-uuid", "")
    tenant = request.headers.get("x-tenant-id", "")
    if not user or not tenant:
        raise HTTPException(401, "Authentication required")
    return user, tenant


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/links")
def get_links(request: Request):
    return {"platforms": storage.links(*identity(request))}


@app.post("/pin")
def create_pin(body: PinRequest, request: Request):
    user, tenant = identity(request)
    return {"pin": storage.create_pin(body.platform, user, tenant), "expires_in": 300}


@app.delete("/links/{platform}")
def delete_link(platform: Literal["telegram", "max"], request: Request):
    user, tenant = identity(request)
    storage.unlink(platform, user, tenant)
    return {"ok": True}
