"""Resolve `module:function` targets, with an optional extra import path."""

from __future__ import annotations

import importlib
import sys


def split_target(target: str) -> tuple[str, str]:
    if ":" not in target:
        raise ValueError(f"expected 'module:function', got {target!r}")
    module_name, attr = target.split(":", 1)
    return module_name, attr


def load(module_name: str):
    return importlib.import_module(module_name)


def resolve(target: str):
    module_name, attr = split_target(target)
    return getattr(load(module_name), attr)


def add_paths(paths: list[str] | None) -> None:
    for p in paths or []:
        if p not in sys.path:
            sys.path.insert(0, p)
