"""What a folder is: a project or not, and if so its name, kind and color.

A folder IS A PROJECT when it is a git repo (it has `.git`) or has a known manifest
(`MANIFESTS`, or an `*.xcodeproj`). Detection reads only small files at the folder's top
level and never raises.

KIND, first match wins:
- `app`: pubspec.yaml, an *.xcodeproj, build.gradle(.kts), or react-native / expo in
  package.json
- `site`: next, astro, vite, svelte, nuxt, gatsby or remix in package.json, or an
  index.html at the top
- `service`: a Dockerfile, or a server framework in pyproject.toml / requirements.txt
  (fastapi, flask, django, ...), go.mod (gin, echo, fiber, chi), Cargo.toml (axum,
  actix-web, rocket, warp) or package.json (express, fastify, koa, hono, nestjs)
- `files`: anything else
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

MANIFESTS = ("package.json", "pubspec.yaml", "pyproject.toml", "Cargo.toml", "go.mod", "Gemfile",
             "build.gradle", "build.gradle.kts", "composer.json", "deno.json")
PALETTE = ("#22c55e", "#3b82f6", "#ef4444", "#f59e0b", "#a855f7", "#14b8a6", "#ec4899",
           "#84cc16", "#f97316", "#6366f1")
APP_JS = ("react-native", "expo")
SITE_JS = ("next", "astro", "vite", "svelte", "@sveltejs/kit", "nuxt", "gatsby", "@remix-run/react")
SERVICE_JS = ("express", "fastify", "koa", "hono", "@nestjs/core")
SERVICE_PY = re.compile(r"\b(fastapi|flask|django|starlette|aiohttp|uvicorn|sanic|tornado|litestar)\b", re.I)
SERVICE_GO = re.compile(r"(gin-gonic/gin|labstack/echo|gofiber/fiber|go-chi/chi|gorilla/mux)")
SERVICE_RS = re.compile(r"^\s*(axum|actix-web|rocket|warp|tide|poem)\s*=", re.M)
READ_MAX = 256_000


def _read(path: Path) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(READ_MAX)
    except OSError:
        return ""


def is_git(path: str) -> bool:
    return os.path.exists(os.path.join(path, ".git"))


def has_manifest(path: str) -> bool:
    try:
        names = os.listdir(path)
    except OSError:
        return False
    return any(n in MANIFESTS or n.endswith(".xcodeproj") for n in names)


def is_project(path: str) -> bool:
    return is_git(path) or has_manifest(path)


def color_for(path: str) -> str:
    """A stable color from the path, so a project keeps it across re-adds."""
    h = int(hashlib.sha1(path.encode()).hexdigest()[:8], 16)
    return PALETTE[h % len(PALETTE)]


def _package_json(p: Path) -> dict:
    try:
        d = json.loads(_read(p / "package.json") or "{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def _js_deps(pkg: dict) -> set[str]:
    out: set[str] = set()
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        if isinstance(pkg.get(key), dict):
            out |= set(pkg[key])
    return out


def name_of(path: str) -> str:
    """The package's own name if it declares one, else the folder name."""
    p = Path(path)
    folder = p.name or path
    name = _package_json(p).get("name")
    if isinstance(name, str) and name.strip():
        return name.strip().rsplit("/", 1)[-1][:120]  # @scope/name -> name
    m = re.search(r"^name:\s*['\"]?([\w.-]+)", _read(p / "pubspec.yaml"), re.M)
    if m:
        return m.group(1)
    return folder


def kind_of(path: str) -> str:
    p = Path(path)
    try:
        names = set(os.listdir(path))
    except OSError:
        return "files"
    pkg = _package_json(p) if "package.json" in names else {}
    deps = _js_deps(pkg)
    if ("pubspec.yaml" in names or any(n.endswith(".xcodeproj") for n in names)
            or "build.gradle" in names or "build.gradle.kts" in names
            or deps & set(APP_JS)):
        return "app"
    if deps & set(SITE_JS) or "index.html" in names:
        return "site"
    if "Dockerfile" in names or deps & set(SERVICE_JS):
        return "service"
    py = _read(p / "pyproject.toml") + _read(p / "requirements.txt")
    if py and SERVICE_PY.search(py):
        return "service"
    if "go.mod" in names and SERVICE_GO.search(_read(p / "go.mod")):
        return "service"
    if "Cargo.toml" in names and SERVICE_RS.search(_read(p / "Cargo.toml")):
        return "service"
    return "files"
