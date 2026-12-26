"""Browser UI for Code Builder. Run with: python -m web.server

One process listens on two local ports: the editor and its API on EDITOR_PORT, and
the generated apps on PREVIEW_PORT. Generated code therefore has a different origin
from the editor, and can't use the API to change files.
"""
import json
import mimetypes
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"
PROJECTS = ROOT / "projects"
LOGS = PROJECTS / ".logs"
EDITOR_PORT = 8765
PREVIEW_PORT = 8766
WORKER_CMD = [sys.executable, "-m", "web.worker"]

MAX_FILE_SIZE = 1_000_000
MAX_FILES = 500
SKIPPED_DIRS = {"node_modules", "__pycache__", "venv"}
PROJECT_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,49}")
RESERVED_NAMES = {"con", "prn", "aux", "nul"} | {f"{d}{n}" for d in ("com", "lpt") for n in range(10)}
FILLER_WORDS = set(
    "a an and app application basic build colourful colorful create css file for generate html in "
    "javascript js make me modern of one page please simple small the using very web webpage website with".split()
)

# Windows takes these from the registry, where .js is sometimes text/plain.
for _type, _ext in [
    ("text/html", ".html"), ("text/css", ".css"), ("text/javascript", ".js"),
    ("text/javascript", ".mjs"), ("application/json", ".json"), ("image/svg+xml", ".svg"),
]:
    mimetypes.add_type(_type, _ext)


# ---------- Projects and files ----------

def project_dir(name: str) -> Path:
    if not PROJECT_NAME.fullmatch(name) or name in RESERVED_NAMES or not (PROJECTS / name).is_dir():
        raise HTTPException(404, "Project not found.")
    return (PROJECTS / name).resolve()


def project_file(name: str, relative: str) -> Path:
    """Resolve a path inside a project, refusing anything that points outside it."""
    root = project_dir(name)
    bad_part = any(p in ("", ".", "..") or p != p.rstrip(". ") for p in relative.split("/"))
    if bad_part or any(c in relative for c in ':\\\0'):
        raise HTTPException(400, "Invalid file path.")
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise HTTPException(400, "Invalid file path.")
    if not path.is_file():
        raise HTTPException(404, "File not found.")
    return path


def list_files(root: Path) -> list[str]:
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED_DIRS and not d.startswith("."))
        found += [(Path(folder) / f).relative_to(root).as_posix() for f in files if not f.endswith(".saving")]
        if len(found) >= MAX_FILES:
            break
    return sorted(found[:MAX_FILES], key=lambda p: (p.count("/"), p.lower()))


def new_project(prompt: str) -> str:
    words = [w for w in re.findall(r"[a-z0-9]+", prompt.lower()) if w not in FILLER_WORDS]
    base = "-".join(words[:4])[:40].strip("-") or "project"
    if base in RESERVED_NAMES:
        base = "project"
    PROJECTS.mkdir(exist_ok=True)
    number = 1
    while True:
        name = base if number == 1 else f"{base}-{number}"
        try:
            (PROJECTS / name).mkdir()
            return name
        except FileExistsError:
            number += 1


# ---------- Builds ----------

class Build:
    """One run of the agent in its own process."""

    def __init__(self, project: str, prompt: str):
        self.state = {
            "status": "running", "project": project, "message": "Planning the project…",
            "step": 0, "total": 0,
        }
        LOGS.mkdir(parents=True, exist_ok=True)
        with open(LOGS / f"{project}.log", "w", encoding="utf-8") as log:
            self.process = subprocess.Popen(
                [*WORKER_CMD, str(PROJECTS / project)],
                cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                text=True, encoding="utf-8",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        self.thread = threading.Thread(target=self._follow, args=(prompt,), daemon=True)
        self.thread.start()

    @property
    def running(self) -> bool:
        return self.state["status"] == "running"

    def _follow(self, prompt: str) -> None:
        try:
            self.process.stdin.write(prompt)
            self.process.stdin.close()
        except OSError:
            pass  # The worker already exited; reported below.
        for line in self.process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if self.running and isinstance(event, dict):
                self.state = {**self.state, **event}
        self.process.wait()
        if self.running:
            log = f"projects/.logs/{self.state['project']}.log"
            self.state = {**self.state, "status": "error", "message": f"The build ended unexpectedly. Details are in {log}."}

    def stop(self) -> None:
        if not self.running:
            return
        self.state = {**self.state, "status": "stopped", "message": "Build stopped. Files written so far were kept."}
        if sys.platform == "win32":
            # A venv's python.exe starts a second process, so end the whole tree.
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.process.pid)], capture_output=True)
        else:
            self.process.kill()
        self.thread.join(timeout=10)


build_lock = threading.Lock()
current_build: Build | None = None


# ---------- Editor API ----------

@asynccontextmanager
async def lifespan(_app):
    yield
    if current_build:
        current_build.stop()


api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@api.middleware("http")
async def guard(request: Request, call_next):
    """Only serve this PC's editor page, not other websites open in the browser."""
    hosts = {f"localhost:{EDITOR_PORT}", f"127.0.0.1:{EDITOR_PORT}"}
    host = request.headers.get("host", "")
    if host not in hosts:
        return JSONResponse({"detail": "Unknown host."}, 403)
    if request.method not in ("GET", "HEAD") and request.headers.get("origin") != f"http://{host}":
        return JSONResponse({"detail": "Changes are only accepted from the editor page."}, 403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        f"frame-src http://*.localhost:{PREVIEW_PORT}; frame-ancestors 'none'"
    )
    return response


class FileContent(BaseModel):
    content: str = Field(max_length=MAX_FILE_SIZE)


class BuildRequest(BaseModel):
    prompt: str = Field(max_length=4000)


@api.get("/api/projects")
def get_projects():
    if not PROJECTS.is_dir():
        return []
    folders = [p for p in PROJECTS.iterdir() if p.is_dir() and PROJECT_NAME.fullmatch(p.name)]
    return [p.name for p in sorted(folders, key=lambda p: p.stat().st_mtime, reverse=True)]


@api.get("/api/projects/{name}")
def get_project(name: str):
    files = list_files(project_dir(name))
    pages = [f for f in files if f.rsplit("/", 1)[-1].lower() == "index.html"]
    pages = pages or [f for f in files if f.lower().endswith(".html")]
    preview = f"http://{name}.localhost:{PREVIEW_PORT}/{pages[0]}" if pages else None
    return {"name": name, "files": files, "preview": preview}


@api.get("/api/projects/{name}/file")
def get_file(name: str, path: str):
    file = project_file(name, path)
    if file.stat().st_size > MAX_FILE_SIZE:
        raise HTTPException(413, "This file is too large to edit here.")
    try:
        return {"content": file.read_bytes().decode("utf-8")}
    except UnicodeDecodeError:
        raise HTTPException(415, "This isn't a text file, so it can't be edited here.")


@api.put("/api/projects/{name}/file")
def put_file(name: str, path: str, body: FileContent):
    file = project_file(name, path)
    if current_build and current_build.running and current_build.state["project"] == name:
        raise HTTPException(409, "This project is still being built. Save when the build ends.")
    content = body.content.replace("\r\n", "\n")
    if b"\r\n" in file.read_bytes():
        content = content.replace("\n", "\r\n")
    # Write beside the file, then swap, so a failed save can't leave half a file.
    handle, temporary = tempfile.mkstemp(dir=file.parent, suffix=".saving")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(content.encode("utf-8"))
        os.replace(temporary, file)
    except OSError as error:
        Path(temporary).unlink(missing_ok=True)
        raise HTTPException(500, f"Couldn't save the file: {error.strerror}.")
    return {"saved": True}


@api.get("/api/build")
def get_build():
    return current_build.state if current_build else {"status": "idle"}


@api.post("/api/build")
def start_build(body: BuildRequest):
    global current_build
    prompt = body.prompt.strip()
    if not prompt:
        raise HTTPException(400, "Describe what you want to build first.")
    with build_lock:
        if current_build and current_build.running:
            raise HTTPException(409, "A build is already running.")
        current_build = Build(new_project(prompt), prompt)
        return current_build.state


@api.post("/api/build/stop")
def stop_build():
    with build_lock:
        if current_build:
            current_build.stop()
    return get_build()


api.mount("/", StaticFiles(directory=STATIC, html=True))


# ---------- Preview of generated apps ----------

preview = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@preview.get("/{path:path}")
def preview_file(path: str, request: Request):
    name, _, rest = request.headers.get("host", "").partition(".")
    if rest != f"localhost:{PREVIEW_PORT}":
        return PlainTextResponse("Unknown host.", 403)
    if not path or path.endswith("/"):
        path += "index.html"
    return FileResponse(project_file(name, path), headers={"Cache-Control": "no-store"})


async def app(scope, receive, send):
    is_preview = scope["type"] == "http" and scope["server"][1] == PREVIEW_PORT
    await (preview if is_preview else api)(scope, receive, send)


def listen(port: int) -> socket.socket:
    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", port))
    except OSError:
        sys.exit(f"Port {port} is already in use. Is Code Builder already open at http://localhost:{EDITOR_PORT}?")
    return sock


def main():
    sockets = [listen(EDITOR_PORT), listen(PREVIEW_PORT)]
    print(f"Code Builder is running at http://localhost:{EDITOR_PORT}  (Ctrl+C to stop)", flush=True)
    uvicorn.Server(uvicorn.Config(app, log_level="warning")).run(sockets=sockets)


if __name__ == "__main__":
    main()
