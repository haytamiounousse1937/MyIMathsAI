"""Independent maths verification with SymPy.

The AI proposes a final answer plus a machine-checkable 'check' description. This module re-derives
the result itself and compares. Expressions come from an AI that reads untrusted web pages, so they are
validated against a strict whitelist BEFORE being parsed.
"""
from __future__ import annotations

import re
import threading

import sympy as sp
from sympy.parsing.sympy_parser import (convert_xor, implicit_multiplication_application, parse_expr,
                                         standard_transformations)

ALLOWED_NAMES = {"sin", "cos", "tan", "cot", "sec", "csc", "asin", "acos", "atan", "sinh", "cosh", "tanh",
                 "exp", "log", "ln", "sqrt", "abs", "pi", "E", "integrate", "diff", "oo"}
_OK_CHARS = re.compile(r"^[A-Za-z0-9_+\-*/^().,\s=]*$")
_TOKEN = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_POWER_CHAIN = re.compile(r"(\^|\*\*)\s*\(?\s*\d+\s*(\^|\*\*)")
TRANSFORMS = standard_transformations + (implicit_multiplication_application, convert_xor)
LETTERS = "abcdefghijklmnopqrstuvwxyzABCDFGHIJKLMNOPQRSTUVWXYZ"  # 'E' is Euler's number


class Unverifiable(Exception):
    pass


def _local() -> dict:
    d = {c: sp.Symbol(c) for c in LETTERS}
    d.update({"E": sp.E, "pi": sp.pi, "ln": sp.log, "abs": sp.Abs})
    return d


def parse(text) -> sp.Expr:
    if text is None or str(text).strip() == "":
        raise Unverifiable("nothing to check")
    s = str(text).strip().replace("−", "-").replace("×", "*").replace("÷", "/")
    if len(s) > 300 or not _OK_CHARS.match(s):
        raise Unverifiable("expression contains unsupported characters")
    if _POWER_CHAIN.search(s):
        raise Unverifiable("expression too complex")
    for tok in _TOKEN.findall(s):
        if tok in ALLOWED_NAMES or len(tok) == 1:
            continue
        raise Unverifiable(f"unsupported name '{tok}'")
    try:
        return parse_expr(s, local_dict=_local(), transformations=TRANSFORMS)
    except Exception:
        raise Unverifiable("could not parse expression")


def same(a: sp.Expr, b: sp.Expr):
    """True / False / None(unknown). Exact simplification first, then numeric sampling."""
    if sp.simplify(a - b) == 0:
        return True
    syms = sorted((a - b).free_symbols, key=str)
    ok = bad = 0
    for p in (0.37, 1.3, 2.1, -0.8, 0.9):
        try:
            sub = {s: p for s in syms}
            va, vb = complex(a.subs(sub).evalf()), complex(b.subs(sub).evalf())
        except Exception:
            continue
        if va != va or vb != vb or abs(va) == float("inf") or abs(vb) == float("inf"):
            continue
        if abs(va - vb) <= 1e-7 * max(1.0, abs(va)):
            ok += 1
        else:
            bad += 1
    if bad:
        return False
    return True if ok >= 3 else None


def _var(check: dict) -> sp.Symbol:
    v = (check.get("variable") or "x").strip()
    if len(v) != 1 or not v.isalpha():
        raise Unverifiable("bad variable")
    return sp.Symbol(v)


def _verify(check: dict) -> dict:
    kind = (check.get("kind") or "none").lower()
    if kind == "none":
        return {"status": "unchecked", "message": "Not machine-checkable (e.g. a word or diagram question)."}

    if kind == "derivative":
        f, claimed, v = parse(check.get("expression")), parse(check.get("claimed")), _var(check)
        r = same(sp.diff(f, v), claimed)
        return _res(r, "derivative matches SymPy", "derivative does NOT match SymPy")

    if kind == "integral":
        f, F, v = parse(check.get("expression")), parse(check.get("claimed")), _var(check)
        r = same(sp.diff(F, v), f)
        return _res(r, "differentiating the answer gives the integrand", "differentiating the answer does NOT give the integrand")

    if kind == "equal":
        r = same(parse(check.get("expression")), parse(check.get("claimed")))
        return _res(r, "expressions are equal", "expressions are NOT equal")

    if kind == "numeric":
        a = complex(parse(check.get("expression")).evalf())
        b = complex(parse(check.get("claimed")).evalf())
        r = abs(a - b) <= 1e-6 * max(1.0, abs(b))
        return _res(r, "numeric value matches", f"numeric value differs (SymPy gives {a.real:.6g}); could be rounding")

    if kind == "equation":
        raw = str(check.get("expression") or "")
        if raw.count("=") != 1 or "==" in raw:
            raise Unverifiable("equation must contain exactly one '='")
        lhs_s, rhs_s = raw.split("=")
        lhs, rhs, v = parse(lhs_s), parse(rhs_s), _var(check)
        parts = [p for p in re.split(r"[;,]|\bor\b", str(check.get("claimed") or "")) if p.strip()]
        if not parts:
            raise Unverifiable("no solutions given")
        sols = [parse(p) for p in parts]
        for s in sols:
            if sp.simplify(lhs.subs(v, s) - rhs.subs(v, s)) != 0:
                return {"status": "mismatch", "message": f"{v} = {s} does NOT satisfy the equation"}
        try:
            true_set = sp.solveset(sp.Eq(lhs, rhs), v, domain=sp.S.Reals)
        except Exception:
            true_set = None
        if isinstance(true_set, sp.FiniteSet):
            distinct = {sp.nsimplify(s) for s in sols}
            if len(true_set) == len(distinct):
                return {"status": "verified", "message": "all solutions satisfy the equation and none are missing"}
            return {"status": "mismatch", "message": f"SymPy finds {len(true_set)} real solution(s), answer lists {len(distinct)}"}
        return {"status": "partial", "message": "each solution satisfies the equation (completeness not checked)"}

    raise Unverifiable(f"unknown check kind '{kind}'")


def _res(r, ok_msg: str, bad_msg: str) -> dict:
    if r is True:
        return {"status": "verified", "message": ok_msg}
    if r is False:
        return {"status": "mismatch", "message": bad_msg}
    return {"status": "unchecked", "message": "SymPy could not decide"}


def verify(check: dict | None, timeout: float = 20.0) -> dict:
    """Never raises. Runs with a time limit so a hard expression cannot freeze the app."""
    if not isinstance(check, dict):
        return {"status": "unchecked", "message": "No machine check provided."}
    box: dict = {}

    def work():
        try:
            box["r"] = _verify(check)
        except Unverifiable as e:
            box["r"] = {"status": "unchecked", "message": f"Not checked: {e}."}
        except Exception:
            box["r"] = {"status": "unchecked", "message": "Not checked: SymPy could not process this."}

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(timeout)
    return box.get("r") or {"status": "unchecked", "message": "Not checked: took too long."}
