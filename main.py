from fastapi import FastAPI

app = FastAPI(title="Світлочас", version="0.5.0", docs_url="/light/docs",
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

import httpx
from datetime import datetime,timedelta

def forecast(city):
    if city not in cities:
        raise HTTPException(404,"Невідоме місто")
    lat,lon = cities[city]
    try:
        r = httpx.get("https://api.open-meteo.com/v1/forecast",timeout=8,params={
            "latitude":lat,"longitude":lon,"timezone":"Europe/Kyiv","forecast_days":7,
            "daily":"sunrise,sunset,precipitation_probability_max"})
        r.raise_for_status()
        daily = r.json()["daily"]
        days = []
        for i in range(7):
            rise = datetime.fromisoformat(daily["sunrise"][i])
            setting = datetime.fromisoformat(daily["sunset"][i])
            rain = int(daily["precipitation_probability_max"][i])
            days.append(dict(day=rise.date().isoformat(), sunrise=rise.strftime("%H:%M"),
                sunset=setting.strftime("%H:%M"),rain=rain,
                morning=(rise+timedelta(minutes=45)).strftime("%H:%M"),
                evening=(setting-timedelta(minutes=45)).strftime("%H:%M")))
        return days
    except (ImportError,httpx.HTTPError,ValueError,KeyError,TypeError,IndexError):
        raise HTTPException(503,"Прогноз тимчасово недоступний. Збережені плани доступні.")

@api.get("/week",summary="Схід, захід та максимальна добова ймовірність опадів")
def week(city:str):
    return forecast(city)

@api.get("/best",summary="День із найменшим ризиком опадів, за рівності перший")
def best(city:str):
    return min(forecast(city),key=lambda d:d["rain"])

import sqlite3
from datetime import date
from contextlib import closing
from pydantic import BaseModel,Field,ConfigDict

database = os.getenv("LIGHT_DB","light.db")

def query(sql,*args):
    with closing(sqlite3.connect(database)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS plans(
            id INTEGER PRIMARY KEY, owner TEXT, city TEXT, day TEXT,
            moment TEXT, note TEXT, done INTEGER DEFAULT 0)""")
        return [dict(row) for row in db.execute(sql,args)]

class Plan(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True,extra="forbid")
    city:str
    day:date
    moment:str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    note:str = Field(min_length=1,max_length=160)

def values(data):
    if data.city not in cities:
        raise HTTPException(422,"Оберіть місто зі списку")
    return data.city,data.day.isoformat(),data.moment,data.note

def single(rows):
    if not rows:
        raise HTTPException(404,"План не знайдено")
    return rows[0]

fields="id,city,day,moment,note,done"

@api.get("/plans",summary="Власні плани за датою")
def plans(owner=Depends(authenticate)):
    return query(f"SELECT {fields} FROM plans WHERE owner=? ORDER BY day,moment",owner)

@api.post("/plans",status_code=201,summary="Запланувати прогулянку")
def create(data:Plan,owner=Depends(authenticate)):
    return single(query(f"INSERT INTO plans(owner,city,day,moment,note) VALUES(?,?,?,?,?) RETURNING {fields}",owner,*values(data)))

@api.get("/plans/{id}",summary="Деталі прогулянки")
def read(id:int,owner=Depends(authenticate)):
    return single(query(f"SELECT {fields} FROM plans WHERE owner=? AND id=?",owner,id))

@api.put("/plans/{id}",summary="Змінити план")
def edit(id:int,data:Plan,owner=Depends(authenticate)):
    return single(query(f"UPDATE plans SET city=?,day=?,moment=?,note=? WHERE owner=? AND id=? RETURNING {fields}",*values(data),owner,id))

@api.patch("/plans/{id}/done",summary="Відмітити виконання або повернути у плани")
def complete(id:int,done:bool,owner=Depends(authenticate)):
    return single(query(f"UPDATE plans SET done=? WHERE owner=? AND id=? RETURNING {fields}",done,owner,id))

@api.delete("/plans/{id}",summary="Видалити прогулянку")
def remove(id:int,owner=Depends(authenticate)):
    return single(query("DELETE FROM plans WHERE owner=? AND id=? RETURNING id",owner,id))

@api.get("/stats",summary="Кількість запланованих і завершених прогулянок")
def stats(owner=Depends(authenticate)):
    rows=plans(owner)
    done=sum(r["done"] for r in rows)
    return {"open":len(rows)-done,"done":done}

app.include_router(api)

from fastapi.responses import FileResponse

@app.get("/light/",include_in_schema=False)
def website():
    return FileResponse(Path(__file__).with_name("index.html"))
