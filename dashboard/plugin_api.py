"""Routes of the plugin's page in the Hermes app, mounted by Hermes at /api/plugins/shinjuku-ai/.

Only a click on the page reaches them. The script itself is in setup_page.py.
"""
from __future__ import annotations

from importlib import import_module
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter()


def _setup():
    from providers import get_provider_profile

    profile = get_provider_profile("shinjuku")
    if profile is None:
        raise HTTPException(503, "Hermes has not loaded the Shinjuku plugin yet. Close Hermes and open it again.")
    return import_module(type(profile).__module__ + ".setup_page").current()


class Start(BaseModel):
    only: Literal["", "money", "model", "again"] = ""


class Answer(BaseModel):
    form: str
    accept: bool
    content: dict[str, bool | str] = {}


@router.get("/state")
def state() -> dict:
    return _setup().view()


@router.post("/start")
def start(body: Start) -> dict:
    _setup().start(body.only)
    return _setup().view()


@router.post("/answer")
def answer(body: Answer) -> dict:
    if not _setup().answer(body.form, body.accept, body.content):
        raise HTTPException(409, "This question is closed. The page shows the next step.")
    return _setup().view()


@router.post("/later")
def later() -> dict:
    _setup().later()
    return _setup().view()


@router.post("/home")
def home() -> dict:
    _setup().home()
    return _setup().view()
