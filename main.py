import os
import re
import time
import sqlite3
import certifi
import pymysql

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv

load_dotenv()
app = FastAPI(title="NovaGroup SQL Studio")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def init_storage():
    with sqlite3.connect("projects.db") as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS projects (
                slug TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                query TEXT NOT NULL
            )
        """)


init_storage()


class SQLRequest(BaseModel):
    query: str


class ProjectRequest(BaseModel):
    name: str
    slug: str = ""
    query: str


def make_slug(text: str) -> str:
    replacements = {
        "o'": "o", "g'": "g",
        "o‘": "o", "g‘": "g",
        "o’": "o", "g’": "g",
        "oʻ": "o", "gʻ": "g",
    }

    slug = text.lower().strip()
    for old, new in replacements.items():
        slug = slug.replace(old, new)

    slug = re.sub(r"[^a-z0-9]+", "-", slug)
    return slug.strip("-")


def get_db_connection():
    return pymysql.connect(
        host=os.getenv("TIDB_HOST"),
        port=int(os.getenv("TIDB_PORT", 4000)),
        user=os.getenv("TIDB_USER"),
        password=os.getenv("TIDB_PASSWORD"),
        database=os.getenv("TIDB_DATABASE"),
        ssl={"ca": certifi.where()},
        cursorclass=pymysql.cursors.DictCursor,
        client_flag=pymysql.constants.CLIENT.MULTI_STATEMENTS
    )


@app.get("/", response_class=HTMLResponse)
def home():
    if os.path.exists("index.html"):
        with open("index.html", encoding="utf-8") as f:
            return f.read()
    return JSONResponse({"status": "ok", "message": "NovaGroup SQL Studio API ishlayapti"})


@app.post("/save")
def save_project(req: ProjectRequest):
    if not req.name.strip():
        raise HTTPException(400, "Loyiha nomini kiriting")

    raw_slug = req.slug.strip() or req.name.strip()
    slug = make_slug(raw_slug)
    if not slug:
        raise HTTPException(400, "Link nomi noto'g'ri (faqat lotin harflari, raqam va - ishlating)")

    with sqlite3.connect("projects.db") as db:
        db.execute("""
            INSERT OR REPLACE INTO projects (slug, name, query)
            VALUES (?, ?, ?)
        """, (slug, req.name.strip(), req.query))

    return {
        "status": "success",
        "name": req.name.strip(),
        "slug": slug,
        "url": f"/p/{slug}"
    }


@app.get("/p/{slug}", response_class=HTMLResponse)
def open_project(slug: str):
    with sqlite3.connect("projects.db") as db:
        project = db.execute(
            "SELECT slug FROM projects WHERE slug = ?", (slug,)
        ).fetchone()

    if not project:
        raise HTTPException(404, "Loyiha topilmadi")

    if os.path.exists("index.html"):
        with open("index.html", encoding="utf-8") as f:
            return f.read()
    return JSONResponse({"status": "ok", "slug": slug})


@app.get("/api/projects/{slug}")
def get_project(slug: str):
    with sqlite3.connect("projects.db") as db:
        db.row_factory = sqlite3.Row
        project = db.execute(
            "SELECT * FROM projects WHERE slug = ?", (slug,)
        ).fetchone()

    if not project:
        raise HTTPException(404, "Loyiha topilmadi")

    return dict(project)


@app.post("/run")
def run_sql(req: SQLRequest):
    if not req.query.strip():
        return {
            "status": "error",
            "message": "SQL so'rov bo'sh bo'lmasligi kerak"
        }

    conn = None
    start = time.perf_counter()

    try:
        conn = get_db_connection()

        with conn.cursor() as cursor:
            cursor.execute(req.query)

            tables = []
            affected_rows = 0

            while True:
                if cursor.description:
                    columns = [col[0] for col in cursor.description]
                    raw_rows = cursor.fetchall()
                    rows = [
                        {
                            k: (
                                v.decode("utf-8", errors="replace")
                                if isinstance(v, (bytes, bytearray))
                                else v
                            )
                            for k, v in row.items()
                        }
                        for row in raw_rows
                    ]
                    tables.append({
                        "columns": columns,
                        "rows": rows
                    })
                else:
                    if cursor.rowcount and cursor.rowcount > 0:
                        affected_rows += cursor.rowcount

                if not cursor.nextset():
                    break

            conn.commit()

        time_ms = round((time.perf_counter() - start) * 1000, 2)

        return {
            "status": "success",
            "tables": tables,
            "affected_rows": affected_rows,
            "time_ms": time_ms
        }

    except Exception as e:
        if conn:
            conn.rollback()

        return {
            "status": "error",
            "message": str(e)
        }

    finally:
        if conn:
            conn.close()