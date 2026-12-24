# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Calls inside ZPDF fit what they call. A name that a module doesn't have
or an argument that a function doesn't take only shows when someone uses
that tool: the comics tool failed that way every time, behind a test that
put something else in the place of the function it called."""

import ast
import importlib
import inspect
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent / "pdfmanager"
FILES = sorted(p for p in ROOT.rglob("*.py") if "__pycache__" not in p.parts)


def _module(name):
    try:
        return importlib.import_module(name)
    except Exception:  # (one for another system, or that needs something not installed)
        return None


def _imported(tree):
    """{name in this file: what it is} for modules and functions of ZPDF;
    a name that stands for different things in the file is left out."""
    known, mixed = {}, set()

    def learn(name, thing):
        if name in known and known[name] is not thing:
            mixed.add(name)
        known[name] = thing

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and (node.module or "").split(".")[0] == "pdfmanager":
            for alias in node.names:
                source = _module(node.module)
                thing = getattr(source, alias.name, None)
                if thing is None:
                    thing = _module(f"{node.module}.{alias.name}")
                if thing is not None:
                    learn(alias.asname or alias.name, thing)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            for arg in [*node.args.args, *node.args.kwonlyargs, *node.args.posonlyargs]:
                mixed.add(arg.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            mixed.add(node.id)
    return {name: thing for name, thing in known.items() if name not in mixed}


def _misfits(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    known = _imported(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            source = _module(node.module)
            for alias in node.names if source is not None else ():
                if alias.name != "*" and not hasattr(source, alias.name) and _module(f"{node.module}.{alias.name}") is None:
                    yield f"{path.name}:{node.lineno}: {node.module} has no {alias.name}"
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and isinstance(node.ctx, ast.Load):
            module = known.get(node.value.id)
            if inspect.ismodule(module) and module.__name__.startswith("pdfmanager") and not hasattr(module, node.attr) \
                    and _module(f"{module.__name__}.{node.attr}") is None:
                yield f"{path.name}:{node.lineno}: {module.__name__} has no {node.attr}"
        if not isinstance(node, ast.Call):
            continue
        what = node.func
        if isinstance(what, ast.Name):
            function = known.get(what.id)
        elif isinstance(what, ast.Attribute) and isinstance(what.value, ast.Name) and inspect.ismodule(known.get(what.value.id)):
            function = getattr(known[what.value.id], what.attr, None)
        else:
            continue
        if not inspect.isfunction(function) or any(isinstance(a, ast.Starred) for a in node.args) \
                or any(k.arg is None for k in node.keywords):
            continue
        try:
            inspect.signature(function).bind(*node.args, **{k.arg: k.value for k in node.keywords})
        except TypeError as exc:
            yield f"{path.name}:{node.lineno}: {function.__name__}: {exc}"


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_calls_fit(path):
    assert list(_misfits(path)) == []
