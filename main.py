from fastapi import FastAPI

app = FastAPI(title="Світлочас", version="0.2.0", docs_url="/light/docs",
              openapi_url="/light/openapi.json", redoc_url=None,
              swagger_ui_oauth2_redirect_url=None)

import os
import time
import logging
import hashlib
import subprocess
from collections import defaultdict, deque
from threading import Lock
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Request, Security
from fastapi.security import APIKeyHeader

def fingerprint(key):
    return hashlib.sha256(key.encode()).hexdigest()

keys = {fingerprint(k.strip()) for k in os.getenv("LIGHT_KEYS","").split(",") if k.strip()}
limit = int(os.getenv("LIGHT_LIMIT","60"))
hits = defaultdict(deque)
lock = Lock()
header = APIKeyHeader(name="X-API-Key", auto_error=False)

def authenticate(request: Request, key: str | None = Security(header)):
    owner = fingerprint(key or "")
    if owner not in keys:
        raise HTTPException(401, "Перевірте API-ключ")
    request.state.actor = owner[:12]
    with lock:
        now = time.monotonic()
        q = hits[owner]
        while q and q[0] <= now - 60:
            q.popleft()
        if len(q) >= limit:
            raise HTTPException(429, "Забагато запитів. Зачекайте хвилину.",
                                headers={"Retry-After":"60"})
        q.append(now)
    return owner

@app.middleware("http")
async def audit(request: Request, call_next):
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        route = getattr(request.scope.get("route"), "path", "-")
        logging.getLogger("uvicorn.error").info("%s UTC key=%s %s %s %s",
            time.strftime("%F %T",time.gmtime()),getattr(request.state,"actor","-"),
            request.method,route,status)

@app.get("/light/health", summary="Стан процесу")
def health():
    return {"ok":True}

@app.get("/light/version", summary="Версія та коміт")
def version():
    sha = os.getenv("LIGHT_COMMIT")
    if not sha:
        try:
            sha = subprocess.check_output(["git","rev-parse","--short","HEAD"],
                  cwd=Path(__file__).parent,text=True,stderr=subprocess.DEVNULL).strip()
        except (OSError, subprocess.CalledProcessError):
            sha = None
    return {"version":app.version,"git":sha}

api = APIRouter(prefix="/light",dependencies=[Depends(authenticate)])
cities = {"Львів":(49.84,24.03),"Київ":(50.45,30.52),"Одеса":(46.48,30.73),
          "Чернівці":(48.29,25.94),"Ужгород":(48.62,22.29),"Івано-Франківськ":(48.92,24.71)}

@api.get("/cities",summary="Міста та координати")
def locations():
    return cities

app.include_router(api)
