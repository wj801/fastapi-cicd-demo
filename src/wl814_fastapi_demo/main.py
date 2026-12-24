"""Run with: python -m uvicorn wl814_fastapi_demo.main:app --reload."""

import os

from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict, StrictInt

app = FastAPI(title="WL814 FastAPI CI Demo", version="0.5.0")


class AddRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    a: StrictInt
    b: StrictInt


@app.get("/")
def index() -> dict[str, str]:
    return {
        "message": "你好，WJ801！这是 GitHub Actions + Docker 第二次自动部署（v0.5.1）。",
        "docs": "/docs",
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/version")
def version() -> dict[str, str]:
    return {"version": app.version, "commit": os.environ.get("APP_COMMIT", "development")}


@app.get("/hello/{name}")
def hello(name: str) -> dict[str, str]:
    return {"message": f"Hello, {name}!"}


@app.post("/add")
def add(body: AddRequest) -> dict[str, int]:
    return {"result": body.a + body.b}
