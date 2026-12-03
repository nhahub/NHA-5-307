"""Offline validator for the generated semantic model (TMDL) -- no Power BI Desktop needed.

What it checks
  * TMDL structure: tab indentation, known objects / properties, every column has a sourceColumn, partitions have a source,
    names are unique, sortByColumn / dataCategory / isKey targets exist, relationship columns exist and have equal types
  * the TMDL files on disk are the same model that semantic_model.py defines (parsed back and compared)
  * M: the final column list of every Power Query table (tracked through Select / Add / Rename steps) equals the TMDL columns
  * DAX: tokenised; balanced brackets; only whitelisted functions; every Table[Column] and [Measure] exists; VAR / RETURN
    structure; no circular measure references; boolean CALCULATE filters never reference a measure directly
usage:  python3 validate_model.py <path to the *.SemanticModel folder>
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import semantic_model as sm

# DAX functions used by the report (every one is a documented DAX function).
DAX_FUNCTIONS = {
    "ALL", "ALLSELECTED", "AVERAGE", "BLANK", "CALCULATE", "CALCULATETABLE", "COALESCE", "COUNTROWS", "DATESINPERIOD",
    "DISTINCTCOUNT", "DIVIDE", "FILTER", "FORMAT", "IF", "ISBLANK", "MAX", "MAXX", "MIN", "NOT", "RANKX", "REMOVEFILTERS",
    "SELECTEDVALUE", "SUM", "SUMX", "AVERAGEX", "SQRT", "TOPN", "EDATE", "WEEKDAY", "TRUE", "FALSE", "VALUES", "DATE", "YEAR", "MONTH", "DAY_", "HASONEVALUE", "ISFILTERED",
}
DAX_KEYWORDS = {"VAR", "RETURN", "ASC", "DESC", "DAY", "Skip", "Dense", "IN", "TRUE", "FALSE"}

TOKEN = re.compile(r"""
    (?P<ws>\s+)
  | (?P<comment>//[^\n]*|--[^\n]*|/\*.*?\*/)
  | (?P<string>"(?:[^"]|"")*")
  | (?P<tname>'(?:[^']|'')+')
  | (?P<bracket>\[(?:[^\]]|\]\])+\])
  | (?P<number>\d+(?:\.\d+)?)
  | (?P<ident>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op>&&|\|\||<>|<=|>=|[-+*/^&=<>(),{}])
""", re.X | re.S)


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.notes: list[str] = []

    def err(self, msg: str) -> None:
        self.errors.append(msg)

    def ok(self) -> bool:
        return not self.errors


# ----------------------------------------------------------------------------------------------- TMDL reader
class Node:
    def __init__(self, kind: str, name: str, indent: int, line: int, head_value: str | None = None) -> None:
        self.kind, self.name, self.indent, self.line = kind, name, indent, line
        self.head_value = head_value          # text after `=` on the object line (measure / partition source / expression)
        self.props: dict[str, str] = {}
        self.flags: set[str] = set()
        self.children: list[Node] = []
        self.block: list[str] = []            # continuation lines of a multi-line expression
        self.desc: list[str] = []


OBJECT_KINDS = {"table", "column", "measure", "partition", "annotation", "relationship", "expression", "ref", "model",
                "database", "cultureInfo", "hierarchy", "level", "role"}
KNOWN_PROPS = {
    "table": {"lineageTag", "dataCategory", "description"},
    "column": {"dataType", "lineageTag", "summarizeBy", "sourceColumn", "formatString", "dataCategory", "sortByColumn",
              "displayFolder", "description"},
    "measure": {"formatString", "displayFolder", "lineageTag", "description", "dataCategory"},
    "partition": {"mode", "source"},
    "relationship": {"fromColumn", "toColumn", "crossFilteringBehavior", "isActive", "fromCardinality", "toCardinality"},
    "expression": {"lineageTag"},
    "model": {"culture", "defaultPowerBIDataSourceVersion", "sourceQueryCulture", "dataAccessOptions"},
    "database": {"compatibilityLevel"},
    "cultureInfo": {"contentType", "linguisticMetadata"},
}
KNOWN_FLAGS = {"table": {"isHidden"}, "column": {"isHidden", "isKey", "isNameInferred"}, "measure": {"isHidden"},
               "model": {"discourageImplicitMeasures"}, "dataAccessOptions": {"legacyRedirects", "returnErrorValuesAsNull"}}


def split_name(text: str) -> tuple[str, str]:
    """`'Job Skills' = m` -> name, rest"""
    text = text.strip()
    if text.startswith("'"):
        i = 1
        while i < len(text):
            if text[i] == "'":
                if i + 1 < len(text) and text[i + 1] == "'":
                    i += 2
                    continue
                break
            i += 1
        return text[1:i].replace("''", "'"), text[i + 1:].strip()
    m = re.match(r"([^\s=:]+)(.*)$", text)
    return (m.group(1), m.group(2).strip()) if m else (text, "")


def parse_tmdl(path: Path, rep: Report) -> list[Node]:
    lines = path.read_text(encoding="utf-8").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    roots: list[Node] = []
    stack: list[Node] = []
    pending_desc: list[str] = []
    i = 0
    while i < len(lines):
        raw = lines[i]
        i += 1
        if not raw.strip():
            continue
        indent = len(raw) - len(raw.lstrip("\t"))
        text = raw.strip()
        if text.startswith("///"):
            pending_desc.append(text[3:].strip())
            continue
        # a continuation line of a multi-line expression?
        if stack:
            top = stack[-1]
            if top.head_value is not None and top.head_value == "" and indent >= top.indent + 2:
                top.block.append(raw[top.indent + 2:])
                continue
            if top.kind == "property-expression" and indent >= top.indent + 2:
                top.block.append(raw[top.indent + 2:])
                continue
        if raw.startswith(" ") or re.match(r"\t* +\S", raw):
            rep.err(f"{path.name}:{i}: space indentation (TMDL needs tabs): {raw[:60]!r}")
            continue
        while stack and stack[-1].indent >= indent:
            stack.pop()
        first = text.split(None, 1)[0]
        parent = stack[-1] if stack else None
        # property or flag?
        m_prop = re.match(r"^([A-Za-z][A-Za-z0-9_]*)\s*:\s*(.*)$", text)
        m_expr_prop = re.match(r"^(source)\s*=\s*(.*)$", text)
        if parent is not None and m_prop and first.rstrip(":") not in OBJECT_KINDS:
            parent.props[m_prop.group(1)] = m_prop.group(2)
            continue
        if parent is not None and m_expr_prop and parent.kind == "partition":
            parent.props["source"] = m_expr_prop.group(2)
            node = Node("property-expression", "source", indent, i, m_expr_prop.group(2))
            node.head_value = m_expr_prop.group(2)
            parent.children.append(node)
            stack.append(node)
            parent.props["__source_node"] = "1"
            continue
        if first in OBJECT_KINDS or first == "annotation":
            rest = text[len(first):].strip()
            name, tail = split_name(rest) if first not in ("model", "database") else (rest or first, "")
            head_value = None
            if tail.startswith("="):
                head_value = tail[1:].strip()
            elif first in ("partition",):
                head_value = tail
            node = Node(first, name, indent, i, head_value)
            node.desc, pending_desc = pending_desc, []
            if first == "relationship":
                node.name = rest
            if parent is None:
                roots.append(node)
            else:
                parent.children.append(node)
            stack.append(node)
            continue
        # bare word => flag
        if parent is not None and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", text):
            parent.flags.add(text)
            continue
        if parent is not None and parent.kind == "model":
            # dataAccessOptions block lines
            parent.flags.add(text)
            continue
        rep.err(f"{path.name}:{i}: cannot interpret line {raw[:70]!r}")
    return roots


def collect_expression(node: Node) -> str:
    """text of a measure / partition source expression"""
    if node.kind == "property-expression":
        first = node.head_value or ""
        body = "\n".join(node.block)
        return (first + "\n" + body).strip() if first else body.strip()
    first = node.head_value or ""
    body = "\n".join(node.block)
    return (first + "\n" + body).strip() if first else body.strip()


# ----------------------------------------------------------------------------------------------- M column tracking
def track_m_columns(m: str) -> list[str] | None:
    """Column names at the end of a generator-written M query, following Select / Add / Rename steps."""
    # step list "Name = expr"  (top level, each step starts at 4 spaces)
    steps = re.findall(r"^    (\w+) = (.*?)(?=,\n    \w+ = |\nin\n)", m, flags=re.S | re.M)
    final = re.search(r"\nin\n\s+(\w+)\s*$", m)
    cols: list[str] | None = None
    for name, expr in steps:
        e = expr.strip()
        if e.startswith("Table.SelectColumns("):
            lst = re.search(r"\{((?:\s*\"[^\"]*\"\s*,?)+)\}", e)
            if lst:
                cols = re.findall(r"\"([^\"]*)\"", lst.group(1))
        elif e.startswith("Table.AddColumn(") and cols is not None:
            mm = re.match(r"Table\.AddColumn\(\w+, \"([^\"]+)\"", e)
            if mm:
                cols = cols + [mm.group(1)]
        elif e.startswith("Table.RenameColumns(") and cols is not None:
            pairs = re.findall(r"\{\"([^\"]+)\", \"([^\"]+)\"\}", e)
            mp = dict(pairs)
            cols = [mp.get(c, c) for c in cols]
        elif e.startswith("Table.FromList(") and name == "AsTable":
            cols = ["Date"]
        elif e.startswith("#table("):
            cols = re.findall(r"#\"([^\"]+)\" =", e)
    return cols


# ----------------------------------------------------------------------------------------------- DAX checks
def tokenize(expr: str, where: str, rep: Report) -> list[tuple[str, str]]:
    toks, pos = [], 0
    while pos < len(expr):
        m = TOKEN.match(expr, pos)
        if not m:
            rep.err(f"{where}: unexpected character {expr[pos]!r} at {pos} in DAX")
            pos += 1
            continue
        pos = m.end()
        kind = m.lastgroup
        if kind in ("ws", "comment"):
            continue
        toks.append((kind, m.group()))
    return toks


def check_dax(name: str, expr: str, tables: dict[str, "sm.Table"], measures: dict[str, "sm.Measure"], rep: Report) -> set[str]:
    where = f"measure [{name}]"
    toks = tokenize(expr, where, rep)
    depth = {"(": 0, "{": 0}
    refs: set[str] = set()
    local_vars: set[str] = set()
    n_var = n_return = 0
    i = 0
    paren_stack: list[str] = []
    while i < len(toks):
        kind, txt = toks[i]
        nxt = toks[i + 1] if i + 1 < len(toks) else (None, "")
        if kind == "op":
            if txt in "({":
                paren_stack.append(txt)
            elif txt in ")}":
                if not paren_stack or {"(": ")", "{": "}"}[paren_stack[-1]] != txt:
                    rep.err(f"{where}: unbalanced {txt!r}")
                else:
                    paren_stack.pop()
        elif kind == "ident":
            up = txt
            if txt == "VAR":
                n_var += 1
                if nxt[0] == "ident":
                    local_vars.add(nxt[1])
                    i += 1
                else:
                    rep.err(f"{where}: VAR without a name")
            elif txt == "RETURN":
                n_return += 1
            elif nxt == ("op", "("):
                if txt not in DAX_FUNCTIONS:
                    rep.err(f"{where}: function {txt}() is not in the verified DAX function list")
            elif nxt[0] == "bracket" and not nxt[1].startswith("[ "):
                # Table[Column]
                if txt not in tables:
                    rep.err(f"{where}: unknown table {txt}")
                else:
                    col = nxt[1][1:-1].replace("]]", "]")
                    if tables[txt].col(col) is None:
                        rep.err(f"{where}: table {txt} has no column [{col}]")
                i += 1
            elif txt in DAX_KEYWORDS or txt in local_vars or txt in tables:
                pass
            else:
                rep.err(f"{where}: unknown identifier {txt!r}")
        elif kind == "tname":
            tn = txt[1:-1].replace("''", "'")
            if nxt[0] == "bracket":
                if tn not in tables:
                    rep.err(f"{where}: unknown table '{tn}'")
                else:
                    col = nxt[1][1:-1].replace("]]", "]")
                    if tables[tn].col(col) is None:
                        rep.err(f"{where}: table '{tn}' has no column [{col}]")
                i += 1
            else:
                if tn not in tables:
                    rep.err(f"{where}: unknown table '{tn}'")
        elif kind == "bracket":
            mname = txt[1:-1].replace("]]", "]")
            if mname in measures:
                refs.add(mname)
            else:
                rep.err(f"{where}: [{mname}] is not a measure")
        i += 1
    if paren_stack:
        rep.err(f"{where}: unclosed {paren_stack}")
    if (n_var > 0 and n_return == 0) or (n_return > n_var):
        # a block of VAR declarations is closed by exactly one RETURN
        rep.err(f"{where}: {n_var} VAR vs {n_return} RETURN")
    # boolean filters in CALCULATE must not call a measure:   CALCULATE(x, Table[Col] = [Measure])
    for m in re.finditer(r"CALCULATE\((.*)\)", expr, flags=re.S):
        pass
    return refs


def find_cycles(graph: dict[str, set[str]]) -> list[list[str]]:
    cycles, state = [], {}

    def dfs(n: str, path: list[str]) -> None:
        state[n] = 1
        for m in graph.get(n, ()):
            if state.get(m) == 1:
                cycles.append(path + [n, m])
            elif state.get(m) is None:
                dfs(m, path + [n])
        state[n] = 2

    for n in graph:
        if state.get(n) is None:
            dfs(n, [])
    return cycles


# bad pattern: a measure used on the right side of a comparison inside a CALCULATE filter argument
def check_measure_in_boolean_filter(name: str, expr: str, measure_names: set[str], rep: Report) -> None:
    flat = " ".join(expr.split())
    for m in re.finditer(r"CALCULATE\(", flat):
        # take the balanced argument text
        depth, j = 1, m.end()
        while j < len(flat) and depth:
            depth += {"(": 1, ")": -1}.get(flat[j], 0)
            j += 1
        args = flat[m.end():j - 1]
        # split top level on commas
        parts, d, cur = [], 0, ""
        for ch in args:
            if ch in "({":
                d += 1
            elif ch in ")}":
                d -= 1
            if ch == "," and d == 0:
                parts.append(cur)
                cur = ""
            else:
                cur += ch
        parts.append(cur)
        for part in parts[1:]:
            p = part.strip()
            if re.match(r"^'?[A-Za-z_][\w ]*'?\[[^\]]+\]\s*(=|<>|<=|>=|<|>)", p):
                right = re.split(r"(?:=|<>|<=|>=|<|>)", p, maxsplit=1)[1]
                for mm in re.finditer(r"(?<![\w'])\[([^\]]+)\]", right):
                    if mm.group(1) in measure_names:
                        rep.err(f"measure [{name}]: boolean CALCULATE filter references measure [{mm.group(1)}] (use a VAR)")


# ----------------------------------------------------------------------------------------------- main validation
def validate(model_dir: Path) -> Report:
    rep = Report()
    d = model_dir / "definition"
    tables = {t.name: t for t in sm.build_tables()}
    measures = {m.name: m for t in tables.values() for m in t.measures}

    # ---- name hygiene
    all_cols = [(t.name, c.name) for t in tables.values() for c in t.columns]
    for t in tables.values():
        names = [c.name for c in t.columns] + [m.name for m in t.measures]
        if len(names) != len(set(names)):
            rep.err(f"table {t.name}: duplicate column / measure names")
    if len(measures) != sum(len(t.measures) for t in tables.values()):
        rep.err("duplicate measure names across tables")
    for mname in measures:
        for tn, cn in all_cols:
            if cn == mname:
                rep.err(f"measure [{mname}] has the same name as column {tn}[{cn}] (ambiguous in DAX)")

    # ---- files present
    for f in ["model.tmdl", "database.tmdl", "relationships.tmdl", "expressions.tmdl", "cultures/en-US.tmdl"]:
        if not (d / f).exists():
            rep.err(f"missing {f}")
    for t in tables.values():
        if not (d / "tables" / f"{t.name}.tmdl").exists():
            rep.err(f"missing tables/{t.name}.tmdl")
    for f in (model_dir.parent / "x").glob("*"):
        pass
    if not (model_dir / "definition.pbism").exists():
        rep.err("missing definition.pbism")

    # ---- parse every table file and compare with the in-memory model
    for t in tables.values():
        path = d / "tables" / f"{t.name}.tmdl"
        if not path.exists():
            continue
        roots = parse_tmdl(path, rep)
        tnodes = [n for n in roots if n.kind == "table"]
        if len(tnodes) != 1 or tnodes[0].name != t.name:
            rep.err(f"{path.name}: expected exactly one `table {t.name}`")
            continue
        tn = tnodes[0]
        cols = [c for c in tn.children if c.kind == "column"]
        meas = [c for c in tn.children if c.kind == "measure"]
        parts = [c for c in tn.children if c.kind == "partition"]
        if [c.name for c in cols] != [c.name for c in t.columns]:
            rep.err(f"{path.name}: columns differ from the model definition")
        if [c.name for c in meas] != [m.name for m in t.measures]:
            rep.err(f"{path.name}: measures differ from the model definition")
        if len(parts) != 1:
            rep.err(f"{path.name}: expected exactly one partition")
        else:
            p = parts[0]
            src_nodes = [c for c in p.children if c.kind == "property-expression"]
            if not src_nodes:
                rep.err(f"{path.name}: partition has no source")
            else:
                src = collect_expression(src_nodes[0])
                want = (t.m or t.dax).strip()
                norm = lambda x: re.sub(r"\s+", " ", x).strip()
                if norm(src) != norm(want):
                    rep.err(f"{path.name}: partition source on disk differs from the definition")
            if p.name != t.name:
                rep.err(f"{path.name}: partition name {p.name!r} should equal table name")
            if "= m" not in (p.head_value or "") and not t.dax and not (p.head_value or "").startswith("m"):
                rep.err(f"{path.name}: partition kind should be m")
        for c, cd in zip(cols, t.columns):
            if "sourceColumn" not in c.props:
                rep.err(f"{path.name}: column {c.name} has no sourceColumn")
            if not cd_inferred(cd) and "dataType" not in c.props:
                rep.err(f"{path.name}: column {c.name} has no dataType")
            if "lineageTag" not in c.props:
                rep.err(f"{path.name}: column {c.name} has no lineageTag")
            for k in c.props:
                if k not in KNOWN_PROPS["column"]:
                    rep.err(f"{path.name}: unknown column property {k}")
            for f in c.flags:
                if f not in KNOWN_FLAGS["column"]:
                    rep.err(f"{path.name}: unknown column flag {f}")
            sb = c.props.get("sortByColumn")
            if sb:
                target = split_name(sb)[0]
                if t.col(target) is None:
                    rep.err(f"{path.name}: sortByColumn {target!r} not found")
            if cd.dtype not in ("string", "int64", "dateTime", "boolean", "double") and not cd.inferred:
                rep.err(f"{path.name}: bad dataType {cd.dtype}")
            if not t.dax:
                if c.props.get("sourceColumn") != cd.name:
                    rep.err(f"{path.name}: sourceColumn {c.props.get('sourceColumn')!r} != column name {cd.name!r}")
        for m_node, md in zip(meas, t.measures):
            e = collect_expression(m_node)
            if re.sub(r"\s+", " ", e).strip() != re.sub(r"\s+", " ", md.expr).strip():
                rep.err(f"{path.name}: measure {md.name} expression on disk differs from the definition")
            for k in m_node.props:
                if k not in KNOWN_PROPS["measure"]:
                    rep.err(f"{path.name}: unknown measure property {k}")
        # M columns
        if t.m:
            tracked = track_m_columns(t.m)
            if tracked is None:
                rep.err(f"table {t.name}: could not track the columns of the M query")
            elif sorted(tracked) != sorted(c.name for c in t.columns):
                rep.err(f"table {t.name}: M query ends with columns {tracked} but the model declares {[c.name for c in t.columns]}")
        # Time table
        if t.category == "Time":
            keys = [c for c in t.columns if c.key]
            if len(keys) != 1 or keys[0].dtype != "dateTime":
                rep.err(f"table {t.name}: a Time table needs exactly one dateTime key column")

    # ---- relationships
    rel_path = d / "relationships.tmdl"
    if rel_path.exists():
        rnodes = [n for n in parse_tmdl(rel_path, rep) if n.kind == "relationship"]
        rels = sm.build_relationships()
        if len(rnodes) != len(rels):
            rep.err("relationships.tmdl: count differs from the definition")
        seen_pairs = set()
        for r in rels:
            for tn, cn in ((r.from_table, r.from_col), (r.to_table, r.to_col)):
                if tn not in tables or tables[tn].col(cn) is None:
                    rep.err(f"relationship {r.from_table}[{r.from_col}] -> {r.to_table}[{r.to_col}]: {tn}[{cn}] not found")
            ft, tt = tables[r.from_table].col(r.from_col), tables[r.to_table].col(r.to_col)
            if ft and tt and ft.dtype != tt.dtype:
                rep.err(f"relationship {r.from_table}[{r.from_col}] -> {r.to_table}[{r.to_col}]: type {ft.dtype} vs {tt.dtype}")
            pair = frozenset((r.from_table, r.to_table))
            if pair in seen_pairs:
                rep.err(f"two relationships between {r.from_table} and {r.to_table}")
            seen_pairs.add(pair)
        # ambiguity: the graph must be a tree rooted at Jobs (no cycles)
        adj: dict[str, set[str]] = {}
        for r in rels:
            adj.setdefault(r.from_table, set()).add(r.to_table)
            adj.setdefault(r.to_table, set()).add(r.from_table)
        # cycle detection in the undirected graph
        visited, parent = set(), {}

        def has_cycle(n: str, p: str | None) -> bool:
            visited.add(n)
            for m in adj.get(n, ()):
                if m == p:
                    continue
                if m in visited or has_cycle(m, n):
                    return True
            return False

        start = next(iter(adj))
        if has_cycle(start, None):
            rep.err("relationship graph has a cycle (would create ambiguous filter paths)")
    # ---- expressions (parameters)
    ex_path = d / "expressions.tmdl"
    if ex_path.exists():
        enodes = [n for n in parse_tmdl(ex_path, rep) if n.kind == "expression"]
        names = {n.name for n in enodes}
        if names != {"ServerName", "DatabaseName"}:
            rep.err(f"expressions.tmdl: parameters {names}")
        for n in enodes:
            if n.name in tables:
                rep.err(f"parameter {n.name} has the same name as a table")
            if "IsParameterQuery=true" not in (n.head_value or ""):
                rep.err(f"parameter {n.name} is not marked IsParameterQuery")
    # ---- model.tmdl refs
    mp = d / "model.tmdl"
    if mp.exists():
        text = mp.read_text(encoding="utf-8")
        for t in tables.values():
            if f"ref table {sm.q(t.name)}\n" not in text:
                rep.err(f"model.tmdl: missing ref table {t.name}")
        if "ref cultureInfo en-US" not in text:
            rep.err("model.tmdl: missing ref cultureInfo")

    # ---- DAX
    graph: dict[str, set[str]] = {}
    for name, md in measures.items():
        graph[name] = check_dax(name, md.expr, tables, measures, rep)
        check_measure_in_boolean_filter(name, md.expr, set(measures), rep)
    for cyc in find_cycles(graph):
        rep.err("circular measure reference: " + " -> ".join(cyc))
    return rep


def cd_inferred(cd) -> bool:
    return getattr(cd, "inferred", False)


if __name__ == "__main__":
    rep = validate(Path(sys.argv[1]))
    for e in rep.errors:
        print("ERROR", e)
    print(f"{len(rep.errors)} error(s)")
    sys.exit(1 if rep.errors else 0)
