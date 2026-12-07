"""Move code between modules without retyping it: methods into a mixin, definitions into a leaf module.

Why
---
Splitting an 8,000-line module by hand means copying thousands of lines
through an editor, and a copy can change a character. This tool cuts the
exact source lines of named members out of one module and pastes them,
unchanged, into a new one, then writes the imports the moved code needs.
tools/golden_lock.py then checks the result (the same source hash for every
member, the same thing behind every global name the code reads).

Two kinds of move
-----------------
  class     the named members (methods, class constants, with the comment
            lines directly above them) of one class go into a new mixin
            class in a new module, and the source class gets the mixin as a
            base:   class Executor:  ->  class Executor(SpotsMixin):
  module    the named module-level definitions (functions, constants) go
            into a new leaf module; the source module imports them back, so
            `from btd6bot.strategy import ANSWERS` keeps working.

Usage
-----
  python tools/move_members.py class SRC.py CLASS NEW.py MIXIN a,b,c --doc "..."
  python tools/move_members.py module SRC.py NEW.py a,b,c --doc "..."
        [--leaf LEAF.py ...]

The global names the moved code reads are imported in the new module: from
the source's own imports, or from a leaf module (--leaf LEAF.py, repeatable)
that holds the definition. A name only the source module itself defines is an
error - the new module would import its parent in a cycle: move that
definition to a leaf module first. Nothing is written when anything is wrong.
"""
from __future__ import annotations

import argparse
import ast
import re
import symtable
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# finding members
# ---------------------------------------------------------------------------

def _first_line(node):
    """First line (1-based) of a definition, its decorators included."""
    decos = getattr(node, "decorator_list", None) or []
    return min([node.lineno] + [d.lineno for d in decos])


def _target_names(node):
    """Names a plain or annotated or augmented assignment binds."""
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
        targets = [node.target]
    else:
        return []
    return [n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)]


def _names_of(node):
    """The names a body statement defines. A statement that defines none (a
    `try:` block, a call made for its effect) is called "@<its first line>":
    code that builds a table step by step has to move as a whole, in order."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        return _target_names(node)
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return []
    if isinstance(node, ast.Expr) and isinstance(getattr(node, "value", None), ast.Constant):
        return []                                   # a docstring
    return [f"@{node.lineno}"]


def _span(lines, node, indent):
    """(first, last) 0-based line indexes of a member: its decorators, its
    body, and the comment lines directly above it (no blank line between)."""
    first = _first_line(node) - 1
    while first > 0:
        prev = lines[first - 1]
        if prev.strip().startswith("#") and (len(prev) - len(prev.lstrip())) == indent:
            first -= 1
        else:
            break
    return first, node.end_lineno - 1


def _members(body, names, lines, indent, what):
    """[(span, node)] in source order for the statements of `body` that define
    one of `names`; every name must be found, and no two may share lines."""
    found, picked = set(), []
    for node in body:
        mine = [n for n in _names_of(node) if n in names]
        if mine:
            found.update(mine)
            picked.append((_span(lines, node, indent), node))
    missing = sorted(set(names) - found)
    if missing:
        raise SystemExit(f"not found in {what}: {missing}")
    picked.sort(key=lambda t: t[0][0])
    for (a, _), (b, _) in zip(picked, picked[1:]):
        if b[0] <= a[1]:
            raise SystemExit(f"members overlap near line {b[0] + 1}")
    return picked


def _paste(lines, picked, gap="\n\n"):
    """The members' source in order, `gap` apart; two that stood on
    consecutive lines (a run of constants) stay on consecutive lines."""
    out, prev_end = "", None
    for (a, b), _ in picked:
        if prev_end is not None:
            out += "\n" if a == prev_end + 1 else gap
        out += "\n".join(lines[a:b + 1])
        prev_end = b
    return out


def _cut(lines, spans):
    """`lines` without the (first, last) spans. The blank lines where a member
    was are folded to what its neighbours already had: one between members of
    a class, two before a top-level definition."""
    drop = {i for a, b in spans for i in range(a, b + 1)}
    cut = None                      # stands in the list where members were
    out = []
    for i, line in enumerate(lines):
        if i in drop:
            if not out or out[-1] is not cut:
                out.append(cut)
            continue
        out.append(line)
    # a run of blank lines and markers that holds a marker becomes the blank
    # lines its neighbours need; runs without one stay as they were
    result, i = [], 0
    while i < len(out):
        if out[i] is cut or not out[i].strip():
            j = i
            while j < len(out) and (out[j] is cut or not out[j].strip()):
                j += 1
            if any(x is cut for x in out[i:j]):
                following = out[j] if j < len(out) else None
                keep = 0 if following is None else (1 if following.startswith((" ", "\t")) else 2)
                result += [""] * keep
            else:
                result += out[i:j]
            i = j
        else:
            result.append(out[i])
            i += 1
    return result


# ---------------------------------------------------------------------------
# the names the moved code reads
# ---------------------------------------------------------------------------

def _globals_read(segments):
    """Names the code `segments` (source texts of members) reads or binds as
    globals. The code is put in a class body so that methods, nested
    functions and plain statements are all read the same way."""
    wrapped = "class _Wrapper:\n" + "\n".join(textwrap.indent(s, "    ") for s in segments) + "\n"
    out = set()

    def walk(table, top):
        for s in table.get_symbols():
            if s.is_global() and (s.is_referenced() or s.is_assigned()):
                out.add(s.get_name())
            elif top and s.is_referenced() and not s.is_assigned() and not s.is_local():
                out.add(s.get_name())
        for child in table.get_children():
            walk(child, False)
    root = next(t for t in symtable.symtable(wrapped, "<moved>", "exec").get_children())
    walk(root, True)
    return out


def _module_globals(tree):
    """{name: (how it is defined, node)} for a module: 'import', 'def' or 'assign'."""
    out = {}
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                out[(a.asname or a.name).split(".")[0]] = ("import", node)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out[node.name] = ("def", node)
        else:
            for n in _target_names(node):
                out[n] = ("assign", node)
    return out


def _import_line(node, name, extra_levels):
    """The import statement of `node` cut down to `name`, its relative level
    raised by extra_levels (when the new module sits deeper in the package)."""
    for a in node.names:
        if (a.asname or a.name).split(".")[0] == name:
            alias = f"{a.name} as {a.asname}" if a.asname else a.name
            if isinstance(node, ast.Import):
                return f"import {alias}"
            return f"from {'.' * (node.level + extra_levels)}{node.module or ''} import {alias}"
    raise KeyError(name)


def _imports_for(needed, src_globals, leaves, src_name):
    """The import block (lines) for the names `needed`."""
    lines, problems, from_leaf = [], [], {}
    for name in sorted(needed):
        if name not in src_globals:
            continue                          # a builtin, or a name the code binds itself
        kind, node = src_globals[name]
        if kind == "import":
            lines.append(_import_line(node, name, 0))
        else:
            leaf = next((lf for lf in leaves if name in lf["names"]), None)
            if leaf is None:
                problems.append(name)
            else:
                from_leaf.setdefault(leaf["dotted"].split(".")[-1], []).append(name)
    if problems:
        raise SystemExit(f"{src_name} itself defines {problems}, which the moved code reads: "
                         f"move them to a leaf module first (and pass it with --leaf)")
    plain = sorted({l for l in lines if l.startswith("import ")})
    third = sorted({l for l in lines if l.startswith(("import numpy", "import yaml"))})
    plain = [l for l in plain if l not in third]
    local = sorted({l for l in lines if l.startswith("from .")})
    for mod, names in sorted(from_leaf.items()):
        if len(names) == 1:
            local.append(f"from .{mod} import {names[0]}")
        else:
            local += [f"from .{mod} import ("] + [f"    {n}," for n in names] + [")"]
    named = sorted({l for l in lines if l.startswith("from ") and not l.startswith("from .")})
    out = []
    for group in (plain + named, third, local):
        if group:
            out += group + [""]
    return out


def _leaf_info(path):
    """The module-level names a leaf module defines (not those it imports)."""
    path = Path(path).resolve()
    mod = _module_globals(ast.parse(path.read_text(encoding="utf-8")))
    return {"dotted": ".".join(path.relative_to(ROOT).with_suffix("").parts),
            "names": {n for n, (kind, _) in mod.items() if kind != "import"}}


def _merge_imports(lines, new_lines):
    """Insert `new_lines` after the last top-level import of the module
    (`lines`), found by syntax, not by guessing."""
    tree = ast.parse("\n".join(lines))
    last = 0
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            last = node.end_lineno
        elif not (isinstance(node, ast.Expr) and isinstance(getattr(node, "value", None), ast.Constant)):
            break
    lines[last:last] = new_lines


# ---------------------------------------------------------------------------
# the two moves
# ---------------------------------------------------------------------------

def move_class_members(src, cls, new, mixin, names, doc, leaves):
    """-> (source text without the members, new module text, import line for the source)."""
    text = Path(src).read_text(encoding="utf-8")
    lines = text.split("\n")
    tree = ast.parse(text)
    cnode = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls)
    indent = cnode.body[0].col_offset
    picked = _members(cnode.body, set(names), lines, indent, f"class {cls}")
    segments = ["\n".join(lines[a:b + 1]) for (a, b), _ in picked]
    needed = _globals_read(segments)
    if cls in needed:
        raise SystemExit(f"the moved members read {cls} by name: they cannot leave {src}")
    imports = _imports_for(needed, _module_globals(tree), leaves, src)
    new_text = (f'"""{doc}"""\n' + "\n".join(imports) + f"\n\nclass {mixin}:\n"
                + _paste(lines, picked) + "\n")
    rest = _cut(lines, [s for s, _ in picked])
    header = next(i for i, l in enumerate(rest) if re.match(rf"class {cls}\b", l))
    m = re.match(rf"class {cls}(\((.*)\))?:", rest[header])
    bases = [b.strip() for b in (m.group(2) or "").split(",") if b.strip()]
    rest[header] = f"class {cls}({', '.join(bases + [mixin])}):"
    return rest, new_text, [f"from .{Path(new).stem} import {mixin}"]


def move_module_defs(src, new, names, doc, leaves):
    """-> (source lines without the definitions, new module text, import lines for the source)."""
    text = Path(src).read_text(encoding="utf-8")
    lines = text.split("\n")
    tree = ast.parse(text)
    picked = _members(tree.body, set(names), lines, 0, f"module {src}")
    segments = ["\n".join(lines[a:b + 1]) for (a, b), _ in picked]
    needed = _globals_read(segments) - set(names)
    imports = _imports_for(needed, _module_globals(tree), leaves, src)
    new_text = f'"""{doc}"""\n' + "\n".join(imports) + "\n" + _paste(lines, picked, "\n\n\n") + "\n"
    rest = _cut(lines, [s for s, _ in picked])
    back = [f"from .{Path(new).stem} import (  # noqa: F401 - re-exported: other modules import these from here"]
    back += [f"    {n}," for n in sorted(names) if not n.startswith("@")] + [")"]
    return rest, new_text, back


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="kind", required=True)
    c = sub.add_parser("class")
    for arg in ("src", "cls", "new", "mixin", "names"):
        c.add_argument(arg)
    m = sub.add_parser("module")
    for arg in ("src", "new", "names"):
        m.add_argument(arg)
    for p in (c, m):
        p.add_argument("--doc", required=True)
        p.add_argument("--leaf", action="append", default=[], help="a leaf module the source already imports from")
    a = ap.parse_args()
    leaves = [_leaf_info(p) for p in a.leaf]
    names = [n for n in a.names.split(",") if n]
    if Path(a.new).exists():
        raise SystemExit(f"{a.new} exists already")
    if a.kind == "class":
        rest, new_text, back = move_class_members(a.src, a.cls, a.new, a.mixin, names, a.doc, leaves)
    else:
        rest, new_text, back = move_module_defs(a.src, a.new, names, a.doc, leaves)
    _merge_imports(rest, back)
    Path(a.new).write_text(new_text, encoding="utf-8")
    Path(a.src).write_text("\n".join(rest), encoding="utf-8")
    print(f"moved {len(names)} members: {a.src} -> {a.new}")


if __name__ == "__main__":
    main()
