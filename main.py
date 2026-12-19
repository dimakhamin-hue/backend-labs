import base64
import datetime
import os
import sqlite3
import time
from typing import Optional
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import json
import urllib.request
import bcrypt
import jwt
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

load_dotenv()

app = FastAPI(title="Учёт расходов")

app.mount("/static", StaticFiles(directory="static"), name="static")


@app.middleware("http")
async def log_and_headers(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    ms = (time.perf_counter() - start) * 1000
    path = request.url.path + ("?" + request.url.query if request.url.query else "")
    print(f"{request.method} {path} {response.status_code} {ms:.1f}ms", flush=True)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(
        "static/index.html",
        headers={"Content-Security-Policy": "default-src 'self'; script-src 'self'"},
    )


DB_PATH = os.getenv("DB_PATH", "budget.db")
JWT_SECRET = os.environ["JWT_SECRET"]
JWT_MINUTES = int(os.getenv("JWT_MINUTES", "60"))

REPORTS_URL = os.getenv("REPORTS_URL")   # адрес второго сервиса 

def notify_reports(event):
    if not REPORTS_URL:
        return
    request = urllib.request.Request(
        REPORTS_URL + "/events",
        data=json.dumps(event).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        urllib.request.urlopen(request, timeout=2).read()
    except Exception:
        raise HTTPException(status_code=503, detail="Сервис отчётов недоступен")


def connect():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def query(sql, params=()):
    con = connect()
    rows = [dict(r) for r in con.execute(sql, params).fetchall()]
    con.close()
    return rows


def execute(sql, params=()):
    con = connect()
    cur = con.execute(sql, params)
    con.commit()
    con.close()
    return cur.lastrowid


con = connect()
con.executescript(open("schema.sql", encoding="utf-8").read())
con.close()


# ---------- Пароли и пользователи ----------

def hash_password(password):
    return bcrypt.hashpw(password.encode()[:72], bcrypt.gensalt()).decode()


def check_password(password, password_hash):
    return bcrypt.checkpw(password.encode()[:72], password_hash.encode())


def find_user(username):
    rows = query("SELECT * FROM users WHERE username = ?", (username,))
    return rows[0] if rows else None


admin_name = os.getenv("ADMIN_USERNAME")
admin_password = os.getenv("ADMIN_PASSWORD")
if admin_name and admin_password and not find_user(admin_name):
    execute(
        "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
        (admin_name, hash_password(admin_password)),
    )

attempts = {}


def authenticate(username, password):
    now = time.time()
    recent = [t for t in attempts.get(username, []) if now - t < 60]
    attempts[username] = recent
    if len(recent) >= 5:
        raise HTTPException(status_code=429, detail="Слишком много попыток входа, подождите минуту")
    user = find_user(username)
    if user is None or not check_password(password, user["password_hash"]):
        recent.append(now)
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")
    return user


def current_user(request: Request):
    header = request.headers.get("Authorization", "")
    if header.startswith("Basic "):
        try:
            username, password = base64.b64decode(header[6:]).decode().split(":", 1)
        except Exception:
            raise HTTPException(status_code=401, detail="Неверный логин или пароль")
        return authenticate(username, password)
    if header.startswith("Bearer "):
        try:
            data = jwt.decode(header[7:], JWT_SECRET, algorithms=["HS256"])
            rows = query("SELECT * FROM users WHERE id = ?", (int(data["sub"]),))
        except (jwt.PyJWTError, KeyError, ValueError):
            raise HTTPException(status_code=401, detail="Недействительный токен")
        if not rows:
            raise HTTPException(status_code=401, detail="Недействительный токен")
        return rows[0]
    raise HTTPException(status_code=401, detail="Нужна авторизация")


def check_owner(category, user):
    if category["owner_id"] != user["id"] and user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Это чужая запись")


# ---------- Модели ----------

class UserIn(BaseModel):
    username: str = Field(min_length=3)
    password: str = Field(min_length=6)


class LoginIn(BaseModel):
    username: str
    password: str


class CategoryIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1)
    monthly_limit: float = Field(ge=0)
    note: str = ""


class CategoryPatch(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: Optional[str] = Field(None, min_length=1)
    monthly_limit: Optional[float] = Field(None, ge=0)
    note: Optional[str] = None


class ExpenseIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    amount: float = Field(gt=0)
    date: datetime.date
    comment: str = ""


@app.exception_handler(RequestValidationError)
async def on_validation_error(request, exc):
    e = exc.errors()[0]
    names = [p for p in e["loc"] if isinstance(p, str) and p not in ("body", "query")]
    return JSONResponse(
        status_code=400,
        content={"error": e["msg"], "field": names[-1] if names else None},
    )


def find_category(id: int):
    rows = query("SELECT * FROM categories WHERE id = ?", (id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Категория не найдена")
    return rows[0]


@app.get("/health")
def health():
    return {"status": "ok"}


# ---------- Авторизация ----------

@app.post("/auth/register", status_code=201)
def register(data: UserIn):
    if find_user(data.username):
        raise HTTPException(status_code=409, detail="Логин уже занят")
    try:
        new_id = execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            (data.username, hash_password(data.password)),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="Логин уже занят")
    return {"id": new_id, "username": data.username, "role": "user"}


@app.post("/auth/login")
def login(data: LoginIn):
    user = authenticate(data.username, data.password)
    expires = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=JWT_MINUTES)
    token = jwt.encode({"sub": str(user["id"]), "exp": expires}, JWT_SECRET, algorithm="HS256")
    return {"access_token": token, "token_type": "bearer"}


@app.get("/auth/me")
def me(user: dict = Depends(current_user)):
    return {"id": user["id"], "username": user["username"], "role": user["role"]}


# ---------- Категории ----------

@app.post("/api/categories", status_code=201)
def create_category(data: CategoryIn, user: dict = Depends(current_user)):
    new_id = execute(
        "INSERT INTO categories (name, monthly_limit, note, owner_id) VALUES (?, ?, ?, ?)",
        (data.name, data.monthly_limit, data.note, user["id"]),
    )
    return find_category(new_id)


@app.get("/api/categories")
def list_categories(
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    name: Optional[str] = None,
    sort: str = "id",
    q: Optional[str] = None,
):
    column = sort.lstrip("-")
    if column not in ("id", "name", "monthly_limit"):
        return JSONResponse(status_code=400, content={"error": "Нельзя сортировать по этому полю", "field": "sort"})
    direction = "DESC" if sort.startswith("-") else "ASC"

    where = []
    params = []
    if name is not None:
        where.append("name = ?")
        params.append(name)
    if q is not None:
        where.append("name LIKE ?")
        params.append(f"%{q}%")
    sql = "SELECT * FROM categories"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += f" ORDER BY {column} {direction} LIMIT ? OFFSET ?"
    params += [limit, offset]
    return query(sql, params)


@app.get("/api/categories/{id}")
def get_category(id: int):
    return find_category(id)


@app.patch("/api/categories/{id}")
def update_category(id: int, data: CategoryPatch, user: dict = Depends(current_user)):
    check_owner(find_category(id), user)
    fields = data.model_dump(exclude_unset=True, exclude_none=True)
    if fields:
        sets = ", ".join(f"{k} = ?" for k in fields)
        execute(f"UPDATE categories SET {sets} WHERE id = ?", [*fields.values(), id])
    return find_category(id)


@app.delete("/api/categories/{id}", status_code=204)
def delete_category(id: int, user: dict = Depends(current_user)):
    check_owner(find_category(id), user)
    execute("DELETE FROM categories WHERE id = ?", (id,))
    return Response(status_code=204)


# ---------- Траты ----------

@app.post("/api/categories/{id}/expenses", status_code=201)
def create_expense(id: int, data: ExpenseIn, user: dict = Depends(current_user)):
    category = find_category(id)
    check_owner(category, user)
    notify_reports({"category_id": id, "amount": data.amount, "date": str(data.date)})
    date = str(data.date)
    month = date[:7]

    con = connect()
    try:
        con.execute("BEGIN IMMEDIATE")
        spent = con.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE category_id = ? AND substr(date, 1, 7) = ?",
            (id, month),
        ).fetchone()[0]
        if spent + data.amount > category["monthly_limit"]:
            raise HTTPException(status_code=409, detail="Превышен месячный лимит категории")
        cur = con.execute(
            "INSERT INTO expenses (category_id, amount, date, comment) VALUES (?, ?, ?, ?)",
            (id, data.amount, date, data.comment),
        )
        con.commit()
        new_id = cur.lastrowid
    finally:
        con.close()

    return {"id": new_id, "category_id": id, "amount": data.amount, "date": date, "comment": data.comment}


@app.get("/api/categories/{id}/expenses")
def list_expenses(id: int):
    find_category(id)
    return query("SELECT * FROM expenses WHERE category_id = ? ORDER BY date", (id,))


@app.get("/api/expenses/stats")
def stats():
    return query(
        "SELECT substr(date, 1, 7) AS month, SUM(amount) AS total, COUNT(*) AS count "
        "FROM expenses GROUP BY month ORDER BY month"
    )