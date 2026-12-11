#!/usr/bin/env python3
"""Keep the documentation scaffold consistent: check, index, board, new.

    python scripts/docs.py check        # metadata, links, staleness, generated blocks
    python scripts/docs.py index        # rewrite every generated block in place
    python scripts/docs.py board        # read-only story board: output/board.html
    python scripts/docs.py new line <slug> --title "..."
    python scripts/docs.py new prespec <line> <name>    # prespec-<name>.md, next step number
    python scripts/docs.py new note <line> <name>       # notes/<name>.md
    python scripts/docs.py new descriptives <line> <prespec-name> [--backfill]
                                                        # notebooks/<line>/descriptives/<name>.ipynb
    python scripts/docs.py new <kind> <line>            # any other template: results, outline, ...
    python scripts/docs.py new source <key>             # docs/data/<key>/README.md
    python scripts/docs.py new design <name>            # docs/design/YYYY-MM-<name>.md
    python scripts/docs.py --root <dir> check           # another repository

Configuration: ``docs/docs.toml`` (doc types, their states, extra files). The
conventions this enforces are in ``docs/conventions.md``. Standard library
only (Python >= 3.11 for ``tomllib``), so it runs in a git hook or in CI
without the project's environment.

**Metadata.** Every Markdown file under the docs root (except templates)
starts with a front-matter block::

    ---
    type: prespec              # a type from docs.toml
    state: recorded            # one of that type's states
    updated: 2026-11-16        # date of the last change of substance
    summary: "One line: what it is, or what came out"
    line: example              # required under docs/lines/<slug>/, equal to <slug>
    depends_on: [results.md]   # optional: paths relative to this file
    part: "Lead 3"             # optional, pre-specs: start of a Part cell in outline.md's Structure table
    descriptives: required     # pre-specs: data checks before the fits (or backfill)
    ---

Only flat ``key: value`` pairs and inline lists ``[a, b]`` are read.

**Generated blocks.** A Markdown file may hold blocks that ``index``
rewrites from the metadata::

    <!-- docs:begin lines -->            one row per line of work (its charter)
    <!-- docs:begin collect section=per-project-choices dir=. recursive -->
                                         the body of one named section from every doc
    <!-- docs:begin docs dir=lines/x --> one row per doc in a folder (relative to
                                         this file; options: ``recursive``, ``sort=path``,
                                         ``columns=summary,state`` (metadata keys);
                                         the default order is the type order in docs.toml,
                                         then ``step``, then path)
    <!-- docs:end -->

``check`` fails if a block is out of date, so status is never typed by hand.

**Checks.** Metadata present and valid; each line folder has a charter
(``README.md``) and its docs carry its slug; every relative Markdown link
in the docs root, the extra files and the notebooks' Markdown cells resolves; a doc is not older than a
doc it depends on (``depends_on``); generated blocks are current.

**Descriptives** (when the prespec states include ``described``). A pre-spec in draft,
confirmed or described carries ``descriptives: required`` (or ``backfill``); older ones without
the field are grandfathered. From ``described`` on, the step's notebook
``notebooks/<line>/descriptives/<name>.ipynb`` and the check record its last cell writes,
``<name>.checks.md``, are tracked; the notebook is executed without error (or fully stripped,
where restricted data keeps outputs out of git) and no check in the record failed. With
``required``, the record's first commit comes strictly before the first commit that sets the
pre-spec to run or recorded (needs full git history).
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    sys.exit("scripts/docs.py needs Python >= 3.11 (tomllib)")

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "docs" / "docs.toml"
REQUIRED = ("type", "state", "updated", "summary")
FM_RE = re.compile(r"\A---\n(.*?)\n---\n", re.S)
LINK_RE = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
BLOCK_RE = re.compile(r"(<!-- docs:begin ([^>]*?) -->\n)(.*?)(<!-- docs:end -->)", re.S)
CODE_RE = re.compile(r"```.*?```|`[^`\n]*`", re.S)


# -- model ------------------------------------------------------------------------------------

@dataclass
class Doc:
    path: Path                          # absolute
    meta: dict = field(default_factory=dict)
    title: str = ""
    body: str = ""

    @property
    def rel(self) -> str:
        return self.path.relative_to(ROOT).as_posix()


def load_config() -> dict:
    with open(CONFIG, "rb") as f:
        cfg = tomllib.load(f)
    cfg.setdefault("root", "docs")
    cfg.setdefault("lines", "docs/lines")
    cfg.setdefault("templates", "docs/templates")
    cfg.setdefault("extra", [])
    cfg.setdefault("exempt", [])
    cfg.setdefault("notebooks", [])
    return cfg


def _scalar(v: str):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    return v


def parse_front_matter(text: str) -> tuple[dict, str]:
    m = FM_RE.match(text)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        k, _, v = line.partition(":")
        v = re.sub(r"\s+#.*$", "", v) if not v.strip().startswith(("\"", "'")) else v
        v = v.strip()
        if v.startswith("[") and v.endswith("]"):
            meta[k.strip()] = [_scalar(x) for x in v[1:-1].split(",") if x.strip()]
        else:
            meta[k.strip()] = _scalar(v)
    return meta, text[m.end():]


def read_doc(path: Path) -> Doc:
    text = path.read_text(encoding="utf-8")
    meta, body = parse_front_matter(text)
    t = re.search(r"^# (.+)$", body, re.M)
    return Doc(path, meta, t.group(1).strip() if t else path.stem, body)


def tracked_md(cfg: dict) -> list[Path]:
    """Markdown files git tracks (or would: untracked but not ignored)."""
    return [ROOT / p for p in _ls_files("*.md") if (ROOT / p).exists()]


def _ls_files(pattern: str) -> list[str]:
    """``git ls-files`` paths, each once: during a merge a conflicted file is listed per stage."""
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", pattern],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return list(dict.fromkeys(out.splitlines()))


def docs_under_root(cfg: dict) -> list[Doc]:
    root, tmpl = ROOT / cfg["root"], ROOT / cfg["templates"]
    exempt = {ROOT / e for e in cfg["exempt"]}
    return [read_doc(p) for p in tracked_md(cfg)
            if root in p.parents and tmpl not in p.parents and p not in exempt]


def line_of(path: Path, cfg: dict) -> str | None:
    lines = ROOT / cfg["lines"]
    if lines in path.parents:
        return path.relative_to(lines).parts[0]
    return None


# -- generated blocks -----------------------------------------------------------------------

def _cell(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def _rel_link(src: Path, dst: Path) -> str:
    return Path(_relpath(dst, src.parent)).as_posix()


def _relpath(dst: Path, start: Path) -> str:
    import os
    return os.path.relpath(dst, start)


def render_lines(host: Path, docs: list[Doc], cfg: dict) -> str:
    lines_dir = ROOT / cfg["lines"]
    rows = [d for d in docs if d.meta.get("type") == "charter" and d.path.parent.parent == lines_dir]
    order = {s: i for i, s in enumerate(cfg["types"]["charter"]["states"])}
    rows.sort(key=lambda d: (order.get(d.meta.get("state"), 99), d.path.parent.name))
    out = ["| Line of work | State | Branch | Updated | Summary |", "|---|---|---|---|---|"]
    for d in rows:
        link = _rel_link(host, d.path.parent) + "/"
        out.append(f"| [{_cell(d.title)}]({link}) | {_cell(d.meta.get('state', ''))} | "
                   f"{_cell(d.meta.get('branch', '—'))} | {_cell(d.meta.get('updated', ''))} | "
                   f"{_cell(d.meta.get('summary', ''))} |")
    return "\n".join(out) + "\n"


def render_docs(host: Path, args: dict, docs: list[Doc], cfg: dict) -> str:
    folder = (host.parent / args.get("dir", ".")).resolve()
    recursive = "recursive" in args
    picked = []
    for d in docs:
        if d.path == host:
            continue
        if d.path.parent == folder or (recursive and folder in d.path.parents):
            picked.append(d)
    rank = {t: i for i, t in enumerate(cfg["types"])}   # docs.toml order is reading order
    if args.get("sort") == "path":
        picked.sort(key=lambda d: d.rel)
    else:
        picked.sort(key=lambda d: (rank.get(d.meta.get("type"), 99), _step(d), d.rel))
    cols = str(args.get("columns", "type,state,updated,summary")).split(",")
    out = ["| Doc | " + " | ".join(c.capitalize() for c in cols) + " |", "|---" * (len(cols) + 1) + "|"]
    for d in picked:
        name = d.path.parent.name if d.path.name == "README.md" else d.path.stem
        cells = []
        for c in cols:
            v = d.meta.get(c, "")
            if isinstance(v, list):
                v = ", ".join(v)
            if c == "state" and d.meta.get("note"):
                v = f"{v} ({d.meta['note']})"
            cells.append(_cell(v))
        out.append(f"| [{_cell(name)}]({_rel_link(host, d.path)}) | " + " | ".join(cells) + " |")
    return "\n".join(out) + "\n"


def _step(d: Doc) -> float:
    try:
        return float(d.meta.get("step", ""))
    except ValueError:
        return float("inf")


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def render_collect(host: Path, args: dict, docs: list[Doc], cfg: dict) -> str:
    """The body of one named section (``section=<slug of its heading>``) from every doc in a
    folder, under a link to its doc. Relative links are rewritten to work from the host."""
    folder = (host.parent / args.get("dir", ".")).resolve()
    recursive, want = "recursive" in args, args.get("section", "")
    rank = {t: i for i, t in enumerate(cfg["types"])}
    picked = [d for d in docs if d.path != host and
              (d.path.parent == folder or (recursive and folder in d.path.parents))]
    picked.sort(key=lambda d: (rank.get(d.meta.get("type"), 99), _step(d), d.rel))
    out = []
    for d in picked:
        parts = re.split(r"^(#{2,6} .+)$", d.body, flags=re.M)
        body = None
        for i in range(1, len(parts), 2):
            if _slug(parts[i].lstrip("#").strip()) == want:
                body = parts[i + 1].strip()
                break
        if not body or body.lower().startswith(("none", "—")):
            continue

        def relink(mm: re.Match) -> str:
            t = mm.group(1)
            if re.match(r"^[a-z][a-z0-9+.-]*:", t) or t.startswith(("#", "/")):
                return mm.group(0)
            path, _, anchor = t.partition("#")
            new = _rel_link(host, (d.path.parent / path).resolve()) + ("#" + anchor if anchor else "")
            return mm.group(0).replace(f"]({t})", f"]({new})")

        body = re.sub(r"\]\(([^)\s]+)\)", lambda mm: relink(mm), body)
        out.append(f"**[{d.title}]({_rel_link(host, d.path)})**\n\n{body}\n")
    return "\n".join(out) if out else "_None._\n"


def _block_args(spec: str) -> tuple[str, dict]:
    parts = spec.split()
    kind, args = parts[0], {}
    for p in parts[1:]:
        k, _, v = p.partition("=")
        args[k] = v or True
    return kind, args


def regenerate(path: Path, docs: list[Doc], cfg: dict) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")

    def sub(m: re.Match) -> str:
        kind, args = _block_args(m.group(2))
        if kind == "lines":
            body = render_lines(path, docs, cfg)
        elif kind == "docs":
            body = render_docs(path, args, docs, cfg)
        elif kind == "collect":
            body = render_collect(path, args, docs, cfg)
        else:
            raise ValueError(f"{path.relative_to(ROOT)}: unknown generated block '{kind}'")
        return m.group(1) + body + m.group(4)

    return text, BLOCK_RE.sub(sub, text)


def _checked_files(cfg: dict) -> list[Path]:
    """Markdown files under the docs root (templates excluded) plus the extra files."""
    root, tmpl = ROOT / cfg["root"], ROOT / cfg["templates"]
    files = [p for p in tracked_md(cfg) if root in p.parents and tmpl not in p.parents]
    return [p for p in dict.fromkeys(files + [ROOT / e for e in cfg["extra"]]) if p.exists()]


def block_hosts(cfg: dict) -> list[Path]:
    hosts = _checked_files(cfg)
    return [p for p in dict.fromkeys(hosts) if p.exists() and "<!-- docs:begin" in p.read_text(encoding="utf-8")]


# -- checks -----------------------------------------------------------------------------------

def check_meta(docs: list[Doc], cfg: dict) -> list[str]:
    errs = []
    types = cfg["types"]
    lines_dir = ROOT / cfg["lines"]
    for d in docs:
        m = d.meta
        if not m:
            errs.append(f"{d.rel}: no front matter")
            continue
        for k in REQUIRED:
            if not m.get(k):
                errs.append(f"{d.rel}: missing '{k}'")
        t = m.get("type")
        if t and t not in types:
            errs.append(f"{d.rel}: unknown type '{t}' (docs.toml: {', '.join(types)})")
        elif t and m.get("state") and m["state"] not in types[t]["states"]:
            errs.append(f"{d.rel}: state '{m['state']}' not allowed for {t} ({', '.join(types[t]['states'])})")
        if m.get("updated"):
            try:
                dt.date.fromisoformat(m["updated"])
            except ValueError:
                errs.append(f"{d.rel}: 'updated' is not YYYY-MM-DD")
        slug = line_of(d.path, cfg)
        if slug and m.get("line") != slug:
            errs.append(f"{d.rel}: 'line' must be '{slug}'")
        if t == "charter" and d.path.parent.parent != lines_dir:
            errs.append(f"{d.rel}: a charter is docs/lines/<slug>/README.md")
    if lines_dir.exists():
        for sub in sorted(p for p in lines_dir.iterdir() if p.is_dir()):
            ch = sub / "README.md"
            if not ch.exists() or read_doc(ch).meta.get("type") != "charter":
                errs.append(f"{sub.relative_to(ROOT)}: no charter (README.md with type: charter)")
    return errs


def check_links(cfg: dict) -> list[str]:
    errs = []
    for p in _checked_files(cfg):
        text = CODE_RE.sub("", p.read_text(encoding="utf-8"))
        for m in LINK_RE.finditer(text):
            target = m.group(1).split("#")[0]
            if not target or re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith("/"):
                continue
            if not (p.parent / target).exists():
                errs.append(f"{p.relative_to(ROOT)}: broken link '{m.group(1)}'")
    return errs


def check_notebook_links(cfg: dict) -> list[str]:
    """Relative links in the Markdown cells of tracked notebooks under ``notebooks``."""
    import json
    errs = []
    dirs = [ROOT / d for d in cfg["notebooks"]]
    for rel in _ls_files("*.ipynb"):
        p = ROOT / rel
        if not p.exists() or not any(d in p.parents for d in dirs):
            continue
        try:
            cells = json.loads(p.read_text(encoding="utf-8")).get("cells", [])
        except json.JSONDecodeError:
            errs.append(f"{rel}: not valid JSON")
            continue
        for c in cells:
            if c.get("cell_type") != "markdown":
                continue
            text = CODE_RE.sub("", "".join(c.get("source", [])))
            for m in LINK_RE.finditer(text):
                target = m.group(1).split("#")[0]
                if not target or re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith("/"):
                    continue
                if not (p.parent / target).exists():
                    errs.append(f"{rel}: broken link '{m.group(1)}'")
    return errs


def check_depends(docs: list[Doc]) -> list[str]:
    errs = []
    for d in docs:
        deps = d.meta.get("depends_on") or []
        if isinstance(deps, str):
            deps = [deps]
        for dep in deps:
            q = (d.path.parent / dep).resolve()
            if not q.exists():
                errs.append(f"{d.rel}: depends_on '{dep}' does not exist")
                continue
            u_dep, u_me = read_doc(q).meta.get("updated", ""), d.meta.get("updated", "")
            if u_dep and u_me and u_dep > u_me:
                errs.append(f"{d.rel}: stale — '{dep}' was updated {u_dep}, this doc {u_me}. "
                            f"Bring it in line, then bump 'updated'.")
    return errs


# -- descriptives -----------------------------------------------------------------------------

DESCRIBED = ("described", "run", "recorded")
FAILED_ROW_RE = re.compile(r"^\|.*\|\s*no\s*\|\s*$", re.M)   # a "| ... | no |" row of <name>.checks.md
D_RULE_RE = re.compile(r"^- \*\*◇ (D\d+)\b.*$", re.M)        # first line of a data-check rule


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def descriptives_paths(d: Doc, cfg: dict) -> tuple[Path, Path]:
    """The step's descriptives notebook and the check record its last cell writes."""
    folder = ROOT / (cfg["notebooks"] or ["notebooks"])[0] / d.path.parent.name / "descriptives"
    name = d.path.stem.removeprefix("prespec-")
    return folder / f"{name}.ipynb", folder / f"{name}.checks.md"


def _tracked(p: Path) -> bool:
    return bool(_git("ls-files", "--cached", "--", p.relative_to(ROOT).as_posix()).stdout.strip())


def _restricted() -> bool:
    """The project names restricted data, so the hooks keep matching notebooks' outputs out of git."""
    f = ROOT / ".githooks" / "restricted-patterns.txt"
    return f.exists() and any(x.strip() and not x.lstrip().startswith("#") for x in f.read_text().splitlines())


def _notebook_errs(nb: Path) -> tuple[list[str], bool]:
    """(problems, stripped): executed top to bottom without an error, or, in a project with
    restricted data, carrying no output at all."""
    import json
    rel = nb.relative_to(ROOT).as_posix()
    try:
        cells = json.loads(nb.read_text(encoding="utf-8")).get("cells", [])
    except json.JSONDecodeError:
        return [f"{rel}: not valid JSON"], False
    code = [c for c in cells if c.get("cell_type") == "code" and "".join(c.get("source", [])).strip()]
    ran = [c.get("execution_count") is not None for c in code]
    if any(o.get("output_type") == "error" for c in code for o in c.get("outputs", [])):
        return [f"{rel}: a cell ended in an error (a failed data check is a stop: ask the author)"], False
    if all(ran):
        return [], False
    if not any(ran) and not any(c.get("outputs") for c in code) and _restricted():
        return [], True
    return [f"{rel}: not every code cell ran (jupyter nbconvert --to notebook --execute --inplace {rel})"], False


def _order_errs(d: Doc, nb: Path, record: Path) -> list[str]:
    """The first commits of the notebook and of its check record are ancestors of, and not the
    same as, the first commit that sets the pre-spec to run or recorded. Fails, never passes,
    when history is missing."""
    if _git("rev-parse", "--is-shallow-repository").stdout.strip() == "true":
        return [f"{d.rel}: shallow clone, cannot show the data checks came before the run "
                f"(fetch the full history: git fetch --unshallow; in CI fetch-depth: 0)"]
    if _git("rev-parse", "--verify", "-q", "HEAD").returncode:
        return [f"{d.rel}: no commit yet, cannot show the data checks came before the run"]
    runs = _git("log", "--format=%H", "-G^state: (run|recorded)", "--", d.rel).stdout.split()
    errs = []
    for f in (nb, record):
        rel = f.relative_to(ROOT).as_posix()
        added = _git("log", "--diff-filter=A", "--format=%H", "--", rel).stdout.split()
        if not added:
            errs.append(f"{d.rel}: {rel} is in no commit yet; commit the descriptives before the "
                        f"commit that sets the step to run")
        elif runs and (added[-1] == runs[-1] or
                       _git("merge-base", "--is-ancestor", added[-1], runs[-1]).returncode):
            errs.append(f"{d.rel}: {rel} (first commit {added[-1][:8]}) does not come before the commit "
                        f"that set the step to run or recorded ({runs[-1][:8]}); a step whose results "
                        f"came first is 'descriptives: backfill'")
    return errs             # no run commit yet: the next commit sets it, after both


def check_descriptives(docs: list[Doc], cfg: dict) -> list[str]:
    if "described" not in cfg["types"].get("prespec", {}).get("states", []):
        return []           # the project has not taken up the descriptives step
    errs = []
    for d in docs:
        if d.meta.get("type") != "prespec":
            continue
        mode, state = d.meta.get("descriptives"), d.meta.get("state")
        if not mode:
            if state in ("draft", "confirmed", "described"):
                errs.append(f"{d.rel}: missing 'descriptives' (required; backfill if the results came first)")
            continue
        if mode not in ("required", "backfill"):
            errs.append(f"{d.rel}: 'descriptives' is required or backfill, not '{mode}'")
            continue
        if mode == "required" and state not in ("draft", "withdrawn"):
            open_ = [m.group(1) for m in D_RULE_RE.finditer(d.body) if "…" in m.group(0)]
            if open_:
                errs.append(f"{d.rel}: ◇ {', '.join(open_)} has no number yet ('…'): state each "
                            f"threshold before the pre-spec is confirmed")
        if state not in DESCRIBED:
            continue
        nb, record = descriptives_paths(d, cfg)
        here = len(errs)
        for p in (nb, record):
            if not p.exists():
                errs.append(f"{d.rel}: no {p.relative_to(ROOT).as_posix()} (python scripts/docs.py new "
                            f"descriptives {d.path.parent.name} {nb.stem}, then run it)")
            elif not _tracked(p):
                errs.append(f"{d.rel}: {p.relative_to(ROOT).as_posix()} is not tracked (git add it)")
        if len(errs) > here:
            continue
        errs += _notebook_errs(nb)[0]
        if FAILED_ROW_RE.search(record.read_text(encoding="utf-8")):
            errs.append(f"{d.rel}: a data check failed in {record.relative_to(ROOT).as_posix()} "
                        f"(a surprise: stop and ask the author)")
        if mode == "required" and state in ("run", "recorded"):
            errs += _order_errs(d, nb, record)
    return errs


def cmd_check(cfg: dict) -> int:
    docs = docs_under_root(cfg)
    errs = (check_meta(docs, cfg) + check_links(cfg) + check_notebook_links(cfg) + check_depends(docs)
            + check_descriptives(docs, cfg))
    for h in block_hosts(cfg):
        try:
            old, new = regenerate(h, docs, cfg)
        except ValueError as e:
            errs.append(str(e))
            continue
        if old != new:
            errs.append(f"{h.relative_to(ROOT)}: generated block out of date (run: python scripts/docs.py index)")
    for e in errs:
        print(e)
    print(f"docs check: {len(docs)} docs, {len(errs)} problem(s)", file=sys.stderr)
    return 1 if errs else 0


def cmd_index(cfg: dict) -> int:
    docs = docs_under_root(cfg)
    n = 0
    for h in block_hosts(cfg):
        old, new = regenerate(h, docs, cfg)
        if old != new:
            h.write_text(new, encoding="utf-8")
            n += 1
            print(f"updated {h.relative_to(ROOT)}")
    print(f"docs index: {n} file(s) updated", file=sys.stderr)
    return 0


# -- board ------------------------------------------------------------------------------------

DECIDED_RE = re.compile(r"\*\*Decided.*?\d{4}-\d{2}-\d{2}", re.S)
ITEM_RE = re.compile(r"^\d+\. ", re.M)
EREF_RE = re.compile(r"\bE(\d+)\b")
ACTIVE = ("draft", "confirmed", "described", "run")
TAG_CLASS = {**dict.fromkeys(("done", "recorded", "complete", "final"), "ok"),
             **dict.fromkeys(("draft", "confirmed", "described", "run", "active", "proposed", "planned"), "info"),
             **dict.fromkeys(("withdrawn", "stopped", "problem(s)"), "warn")}
CSS = """:root{--bg:#f7f7f5;--fg:#1d1d1d;--mut:#666;--card:#fff;--line:#d9d9d6;--ok:#1a7f37;--okbg:#dcf5e3;
--mid:#8a5a00;--midbg:#fff3c4;--info:#0b62c4;--infobg:#e0efff;--warn:#c62828;--warnbg:#fde7e7}
@media(prefers-color-scheme:dark){:root{--bg:#151515;--fg:#e4e4e4;--mut:#9a9a9a;--card:#1e1e1e;--line:#353535;
--ok:#4cc26a;--okbg:#13291b;--mid:#e0a930;--midbg:#2d2410;--info:#6cb0ff;--infobg:#102540;--warn:#ff6b6b;--warnbg:#3a1717}}
body{font:15px/1.5 system-ui,sans-serif;max-width:66rem;margin:0 auto;padding:1rem;background:var(--bg);color:var(--fg)}
a{color:var(--info)}h1{margin:.2em 0}h2{display:inline;font-size:1.35em;margin:0}
h3{margin:1.4em 0 .4em;font-size:.85em;text-transform:uppercase;letter-spacing:.05em;color:var(--mut)}
details.line{border-top:2px solid var(--line);padding-top:.8rem;margin-top:1.4rem}summary{cursor:pointer}
.tag{display:inline-block;border-radius:999px;padding:0 .6em;font-size:.78em;font-weight:600;white-space:nowrap;
background:var(--line);color:var(--fg);vertical-align:middle;margin:0 .15em;text-decoration:none}
.ok{color:var(--ok);background:var(--okbg)}.mid{color:var(--mid);background:var(--midbg)}
.info{color:var(--info);background:var(--infobg)}.warn{color:var(--warn);background:var(--warnbg)}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:.7em 1em;margin:.6em 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(19rem,1fr));gap:0 .7em}.grid .card{margin:.35em 0}
.k{font-size:.78em;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--mut)}
.mut{color:var(--mut)}.row{margin:.5em 0;padding-left:.8em;border-left:3px solid var(--line)}
.step{margin:.6em 0;padding:.5em .8em;border:1px dashed var(--line);border-radius:6px}
.open{border-left:3px solid var(--mid);padding-left:.7em;margin:.4em 0}
button{float:right;font:inherit;font-size:.8em;cursor:pointer;margin-left:.5em}code{font-size:.9em}
ul{margin:.25em 0;padding-left:1.2em}li{margin:.15em 0}"""


def _section(body: str, num: int) -> str:
    m = re.search(rf"^## {num}\. .*?\n(.*?)(?=^## |\Z)", body, re.S | re.M)
    return m.group(1) if m else ""


def _named(body: str, name: str) -> str:
    """Body of the '## [n. ]<name>' section."""
    m = re.search(rf"^## (?:\d+\. )?{re.escape(name)}.*?\n(.*?)(?=^## |\Z)", body, re.S | re.M)
    return m.group(1) if m else ""


def _para(body: str, label: str) -> str:
    """The paragraph that opens with '**<label>.**' or '**<label>:**', without the label."""
    m = re.search(rf"^\*\*{label}[.:]\*\*[ \t]*((?:.+\n?)*)", body, re.M)
    return " ".join(m.group(1).split()) if m else ""


def _bullets_after(body: str, label: str) -> list[str]:
    """The bullet list right after the '**<label>:**' paragraph."""
    m = re.search(rf"^\*\*{label}[.:]\*\*.*\n(?:.+\n)*\n((?:[-*] .*\n(?:[ \t]+\S.*\n)*)+)", body, re.M)
    return [" ".join(b.split()) for b in re.split(r"^[-*] ", m.group(1), flags=re.M)[1:]] if m else []


def _rows(table: str) -> list[list[str]]:
    rows = [[c.strip() for c in r.strip().strip("|").split("|")] for r in table.splitlines() if r.startswith("|")]
    return [r for r in rows if r and r[0] and not set(r[0]) <= set("-: ")]


def decisions(body: str) -> list[tuple[str, bool]]:
    """(text, decided) for each numbered item of '## 0.'; decided once a '**Decided' marker is
    followed by a date anywhere in the item."""
    return [(t, bool(DECIDED_RE.search(t))) for t in (" ".join(p.split()) for p in ITEM_RE.split(_section(body, 0))[1:])]


def open_decisions(body: str) -> list[str]:
    return [t for t, done in decisions(body) if not done]


def outline_parts(line_dir: Path) -> list[list[str]]:
    """Rows of the outline's '## Structure' table: Part, Role, then any further columns."""
    f = line_dir / "outline.md"
    return _rows(_named(f.read_text(encoding="utf-8"), "Structure"))[1:] if f.exists() else []


def charter_rows(body: str) -> list[list[str]]:
    """Rows of the charter's 'Part | Status | ...' table (storylines with their status and results)."""
    m = re.search(r"^\| *Part *\| *Status *\|.*\n((?:\|.*\n?)*)", body, re.M)
    return _rows(m.group(1)) if m else []


def evidence(line_dir: Path) -> dict[str, tuple[str, str]]:
    """{'E12': (title, body)} from the '### E12. Title' sections of the line's results page."""
    f = line_dir / "results.md"
    text = f.read_text(encoding="utf-8") if f.exists() else ""
    return {f"E{n}": (t.strip(), b) for n, t, b in
            re.findall(r"^#{2,4} E(\d+)\. ([^\n]+)\n(.*?)(?=^#{2,3} |\Z)", text, re.S | re.M)}


def own_evidence(d: Doc, ev: dict[str, tuple[str, str]]) -> list[str]:
    """The E sections that record this pre-spec: those linking its file, else the E refs in the
    sentences of its Status paragraph that point to results.md (where the leads written after
    their results cite their evidence)."""
    linked = " ".join(k for k, (_, b) in ev.items() if d.path.name in b)
    cited = " ".join(x for x in re.split(r"(?<=\.) ", _para(d.body, "Status")) if "results.md" in x)
    return [k for k in _refs(linked or cited) if k in ev]


def part_index(label: str, parts: list) -> int | None:
    """Index of the first Part cell starting with ``label`` (None if no label or no match)."""
    return next((i for i, p in enumerate(parts) if label and p[0].lower().startswith(label.lower())), None)


def _md(s: str) -> str:
    """Inline Markdown as escaped HTML: links reduced to their text, code, bold, italics."""
    s = html.escape(" ".join(s.split()), quote=False)
    s = re.sub(r"\[([^\]]+)\]\([^)\s]+\)", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    return re.sub(r"(?<![*\w])\*([^*\s][^*]*)\*(?![*\w])", r"<i>\1</i>", s)


def _tag(text: str) -> str:
    cls = TAG_CLASS.get(text.split()[-1].lower(), "mid") if text else ""
    return f'<span class="tag {cls}">{html.escape(text)}</span>' if text else ""


def _href(p: Path) -> str:
    return html.escape(Path(os.path.relpath(p, ROOT / "output")).as_posix(), quote=True)


def _evidence(refs: list[str], ev: dict[str, tuple[str, str]], line_dir: Path) -> str:
    res = _href(line_dir / "results.md")
    items = []
    for r in refs:
        t = ev.get(r, ("", ""))[0]
        anchor = re.sub(r"[^\w\- ]", "", f"{r}. {t}".lower()).replace(" ", "-")
        items.append(f'<li><a href="{res}#{anchor}">{r}</a> {html.escape(t)}</li>')
    return f'<ul class="mut">{"".join(items)}</ul>' if items else ""


def _refs(text: str) -> list[str]:
    return [f"E{n}" for n in sorted(set(EREF_RE.findall(text)), key=int)]


def _spec_card(d: Doc, branch: str, ev: dict[str, tuple[str, str]]) -> str:
    e = html.escape
    state, step = d.meta.get("state", ""), e(str(d.meta.get("step", "?")))
    m = re.search(r"\*\*Outcome in one line:\*\*[ \t]*(.+)", d.body)
    outcome = m.group(1).strip() if m and not m.group(1).startswith("(") else d.meta.get("summary", "")
    rules = [r.split("\n")[0] for r in re.findall(r"^- (.+)$", _section(d.body, 4), re.M)]
    nb = next((x for x in LINK_RE.findall(d.body) if x.endswith(".ipynb")), None)
    dec = decisions(d.body)
    open_, done = [t for t, ok in dec if not ok], [t for t, ok in dec if ok]
    refs = own_evidence(d, ev)
    out = ['<div class="step">']
    if state in ACTIVE:
        report = "report per AGENTS.md 'Reporting to the author'."
        task = (f"Execute this step per AGENTS.md 'Executing a confirmed step'; {report}"
                if state != "draft" else f"Draft its §0 decisions and stop; {report}")
        prompt = f"Repo: {ROOT}\nBranch: {branch}\nPre-spec: {d.rel}\n{task}"
        out.append(f'<button data-p="{e(prompt, quote=True)}" onclick="navigator.clipboard.writeText'
                   f'(this.dataset.p);this.textContent=\'Copied\'">Copy prompt</button>')
    out.append(f'<b>Step {step}: {e(d.title.removesuffix(" (Pre-Specification)"))}</b> {_tag(state)}'
               + (f" {_tag('not in results.md')}" if state == "recorded" and ev and not refs else "")
               + (f' <span class="mut">{e(d.meta["note"])}</span>' if d.meta.get("note") else "")
               + f"<div>{_md(outcome)}</div>")
    if refs:
        out.append(f'<div class="k">Results</div>{_evidence(refs, ev, d.path.parent)}')
    if open_:
        out.append(f'<div class="open"><div class="k">Open decisions ({len(open_)})</div><ul>'
                   + "".join(f"<li>{_md(t)}</li>" for t in open_) + "</ul></div>")
    if done:
        out.append(f"<details><summary>{len(done)} decision(s) taken</summary><ul>"
                   + "".join(f"<li>{_md(t)}</li>" for t in done) + "</ul></details>")
    if rules:
        out.append(f"<details><summary>{len(rules)} ◇ rule(s)</summary><ul>"
                   + "".join(f"<li>{_md(r)}</li>" for r in rules) + "</ul></details>")
    links = f'<a href="{_href(d.path)}">pre-spec</a>'
    if nb:
        links += f' · <a href="{_href(d.path.parent / nb)}">notebook</a>'
    return "\n".join(out) + f'<div class="mut">{links}</div></div>'


def _story_card(head: str, rows: list[list[str]], specs: list[Doc], branch: str,
                ev: dict[str, tuple[str, str]], line_dir: Path) -> str:
    tags = list(dict.fromkeys(r[1] for r in rows if len(r) > 1 and r[1]))
    tags += [f"step {d.meta.get('step', '?')} {d.meta['state']}" for d in specs if d.meta.get("state") in ACTIVE]
    if not tags:
        tags = ["recorded" if specs else "planned"]
    out = [f'<div class="card">{head} {"".join(_tag(t) for t in tags)}']
    for r in rows:
        r = r + [""] * (4 - len(r))
        out.append(f'<div class="row">{_tag(r[1])} <b>{_md(r[0])}</b>: {_md(r[2])}'
                   f"{_evidence(_refs(r[3]), ev, line_dir)}</div>")
    out += [_spec_card(d, branch, ev) for d in specs]
    return "\n".join(out) + "</div>"


def _line(ch: Doc, docs: list[Doc], cfg: dict, errs: list[str]) -> str:
    e = html.escape
    line_dir, state = ch.path.parent, ch.meta.get("state", "")
    slug, branch = line_dir.name, ch.meta.get("branch", "—")
    specs = sorted((d for d in docs if d.meta.get("type") == "prespec" and d.path.parent == line_dir),
                   key=lambda d: (_step(d), d.rel))
    parts, rows, ev = outline_parts(line_dir), charter_rows(ch.body), evidence(line_dir)
    counts = ", ".join(f"{n} {s}" for s in cfg["types"].get("prespec", {}).get("states", [])
                       if (n := sum(d.meta.get("state") == s for d in specs)))
    bad = [x for x in errs if x.startswith((f"docs/lines/{slug}/", f"docs/lines/{slug}:"))]
    open_ = [(d, t) for d in specs for t in open_decisions(d.body)]
    active = [d for d in specs if d.meta.get("state") in ACTIVE]
    out = [f'<details class="line" id="{e(slug)}"{"" if state in ("complete", "stopped") else " open"}><summary>'
           f'<h2>{e(ch.title)}</h2> {_tag(state)} <span class="tag">{e(branch)}</span> '
           f'<span class="mut">updated {e(ch.meta.get("updated", ""))} · {e(counts or "no pre-specs")}</span>'
           + (f" {_tag(f'{len(bad)} problem(s)')}" if bad else "")
           + f'<div class="mut">{_md(ch.meta.get("summary", ""))}</div></summary>',
           "<h3>Current state</h3><div class=\"grid\">"]
    if q := _para(ch.body, "Question"):
        out.append(f'<div class="card"><div class="k">Question</div>{_md(q)}</div>')
    if s := _para(ch.body, "State"):
        out.append(f'<div class="card"><div class="k">Where it stands</div>{_md(s)}</div>')
    nxt, nxt_items = _para(ch.body, "Next"), _bullets_after(ch.body, "Next")
    if nxt or nxt_items:
        out.append(f'<div class="card"><div class="k">Next</div>{_md(nxt)}'
                   + (f'<ul>{"".join(f"<li>{_md(b)}</li>" for b in nxt_items)}</ul>' if nxt_items else "")
                   + "</div>")
    out.append('<div class="card"><div class="k">Active steps</div>' + (
        "<ul>" + "".join(f'<li>{_tag(d.meta["state"])} Step {e(str(d.meta.get("step", "?")))}: {e(d.title.removesuffix(" (Pre-Specification)"))}</li>'
                         for d in active) + "</ul>" if active else "None.") + "</div>")
    out.append(f'<div class="card"><div class="k">Open decisions ({len(open_)})</div>' + (
        "<ul>" + "".join(f'<li>Step {e(str(d.meta.get("step", "?")))}: {_md(t)} <a href="{_href(d.path)}">pre-spec</a></li>'
                         for d, t in open_) + "</ul>" if open_ else "None: every §0 item is decided.") + "</div>")
    if bad:
        out.append('<div class="card"><div class="k">docs.py check problems</div><ul>'
                   + "".join(f"<li>{e(x)}</li>" for x in bad) + "</ul></div>")
    out.append("</div>")
    spec_at = {}
    for d in specs:
        spec_at.setdefault(part_index(d.meta.get("part", ""), parts), []).append(d)
    row_at = {}
    for r in rows:
        row_at.setdefault(part_index(r[0].split(":")[0].strip(), parts), []).append(r)
    if parts or rows or specs:
        out.append("<h3>Storylines</h3>")
    for i, p in enumerate(parts):
        p = p + [""] * (3 - len(p))
        head = (f"<b>{_md(p[0])}</b> <span class=\"mut\">{_md(p[1])}"
                + (f" · identifies: {_md(p[2])}" if p[2] else "") + "</span>")
        out.append(_story_card(head, row_at.get(i, []), spec_at.get(i, []), branch, ev, line_dir))
    if row_at.get(None) or spec_at.get(None):
        out.append(_story_card("<b>Other storylines</b> <span class=\"mut\">no matching part in outline.md</span>",
                               row_at.get(None, []), spec_at.get(None, []), branch, ev, line_dir))
    return "\n".join(out) + "</details>"


def _overview(charters: list[Doc], docs: list[Doc]) -> str:
    """Top of the board: what each running line needs from the author (its charter's 'Needs the
    author' paragraph; without one, a count of the draft pre-specs' undecided items), then one
    card per line that is not stopped, with its question and where it stands."""
    e = html.escape
    need = []
    for c in charters:
        if c.meta.get("state") in ("complete", "stopped"):
            continue
        head = f'<a href="#{e(c.path.parent.name)}"><b>{e(c.title)}</b></a>'
        txt = re.sub(r"<!--.*?-->", "", _para(c.body, "Needs the author"), flags=re.S).strip()
        items = _bullets_after(c.body, "Needs the author")
        if txt or items:
            if items or txt.lower().rstrip(".") != "none":
                need.append(f"<li>{head}: {_md(txt)}"
                            + (f"<ul>{''.join(f'<li>{_md(b)}</li>' for b in items)}</ul>" if items else "")
                            + "</li>")
            continue
        n = sum(len(open_decisions(d.body)) for d in docs if d.meta.get("type") == "prespec"
                and d.path.parent == c.path.parent and d.meta.get("state") == "draft")
        if n:
            need.append(f'<li>{head}: <span class="mut">not stated in the charter; its draft pre-specs '
                        f'have {n} item(s) without a "Decided" marker.</span></li>')
    out = ["<h3>What needs you</h3>",
           '<div class="card">' + (f"<ul>{''.join(need)}</ul>" if need else "Nothing: no open decisions.") + "</div>",
           '<h3>The story so far</h3><div class="grid">']
    for c in charters:
        if c.meta.get("state") == "stopped":
            continue
        q, s = _para(c.body, "Question"), _para(c.body, "State") or c.meta.get("summary", "")
        out.append(f'<div class="card"><a href="#{e(c.path.parent.name)}"><b>{e(c.title)}</b></a> '
                   f'{_tag(c.meta.get("state", ""))}'
                   + (f'<div class="k">Question</div>{_md(q)}' if q else "")
                   + f'<div class="k">Where it stands</div>{_md(s)}</div>')
    return "\n".join(out) + "</div><h3>Lines in detail</h3>"


def render_board(cfg: dict) -> str:
    e = html.escape
    docs = docs_under_root(cfg)
    errs = check_meta(docs, cfg) + check_links(cfg) + check_depends(docs)
    order = {s: i for i, s in enumerate(cfg["types"]["charter"]["states"])}
    lines_dir = ROOT / cfg["lines"]
    charters = sorted((d for d in docs if d.meta.get("type") == "charter" and d.path.parent.parent == lines_dir),
                      key=lambda d: (order.get(d.meta.get("state"), 99), d.path.parent.name))
    nav = " · ".join(f'<a href="#{e(c.path.parent.name)}">{e(c.title)}</a> {_tag(c.meta.get("state", ""))}'
                     for c in charters)
    return "\n".join([f"<!doctype html><meta charset=utf-8><meta name=viewport content=\"width=device-width\">"
                      f"<title>Story board</title><style>{CSS}</style><h1>Story board</h1>"
                      f'<p class="mut">Generated {dt.date.today()} by <code>scripts/docs.py board</code> from the '
                      f"line charters, outlines, results pages and pre-specs. Read-only: edit the Markdown.</p>"
                      f"<p>{nav}</p>", _overview(charters, docs), *(_line(c, docs, cfg, errs) for c in charters)])


def cmd_board(cfg: dict) -> int:
    dest = ROOT / "output" / "board.html"
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(render_board(cfg), encoding="utf-8")
    print(dest)
    return 0


# -- new --------------------------------------------------------------------------------------

def _fill(template: Path, dest: Path, **kw) -> None:
    if dest.exists():
        sys.exit(f"{dest.relative_to(ROOT)} exists")
    text = template.read_text(encoding="utf-8")
    kw.setdefault("date", dt.date.today().isoformat())
    for k, v in kw.items():
        text = text.replace("{{" + k + "}}", str(v))
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    print(f"created {dest.relative_to(ROOT)}")


def _next_step(folder: Path) -> int:
    steps = []
    for p in folder.glob("prespec-*.md"):
        try:
            steps.append(int(float(read_doc(p).meta.get("step", ""))))
        except ValueError:
            pass
    return max(steps, default=0) + 1


SPECIAL = {"line", "prespec", "note", "source", "design", "descriptives"}

# (title, code) per ◇ D check of the descriptives notebook; outcomes appear pooled only.
D_CHECKS = [
    ("Panel keys are unique", "checks.append(dsc.keys_unique(df, KEYS))\nchecks[-1]"),
    ("Balance, or only the gaps the pre-spec lists",
     "checks.append(dsc.balance(df, UNIT, PERIOD, allowed_missing=0))\nchecks[-1]"),
    ("Missingness by variable and period (no outcome)",
     "checks.append(dsc.missingness(df, NOT_OUTCOMES, PERIOD, max_share=0.0))\nchecks[-1]"),
    ("Ranges and impossible values",
     "checks.append(dsc.bounds(df, {}))           # {column: (low, high)}; None for no bound\n"
     "# checks.append(dsc.parts_within_total(df, 'part', 'total'))\nchecks[-1]"),
    ("Sample flow against the expected N",
     "checks.append(dsc.sample_flow([            # (restriction, N after it, N expected or None)\n"
     "    (\"analysis frame\", len(df), None),\n]))\nchecks[-1]"),
    ("Exposure: distribution, treated units, clusters",
     "checks.append(dsc.exposure(df, EXPOSURE, UNIT, CLUSTER, min_clusters=None))\n"
     "dsc.distribution_table(df, [EXPOSURE])"),
    ("Jumps and coding breaks (period totals, no outcome)",
     "checks.append(pd.concat([dsc.jumps(df, c, PERIOD, max_change=0.5) for c in SERIES]))\nchecks[-1]"),
    ("Outcomes, pooled only",
     "checks.append(pd.concat([dsc.outcome_pooled(df[c]) for c in OUTCOMES]))\n"
     "dsc.distribution_table(df, OUTCOMES)"),
]


def _package() -> str:
    try:
        with open(ROOT / "pyproject.toml", "rb") as f:
            return tomllib.load(f)["project"]["name"].replace("-", "_")
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return "TODO_package"


def descriptives_notebook(spec: Doc, nb: Path, record: Path, backfill: bool) -> dict:
    """The skeleton of a step's descriptives notebook (nbformat 4, built with json only)."""
    def md(text: str) -> dict:
        return {"cell_type": "markdown", "metadata": {}, "source": text.splitlines(keepends=True)}

    def code(text: str) -> dict:
        return {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [],
                "source": text.splitlines(keepends=True)}

    title = spec.title.removesuffix(" (Pre-Specification)")
    cells = [md(f"**Backfill.** Written {dt.date.today()}, after this step's results were seen. It "
                f"shows the data are clean; it does not show the checks came before the fits.")] if backfill else []
    cells += [
        md(f"# Data checks: {title}\n\nPre-spec: [{spec.path.name}]({_rel_link(nb, spec.path)}), the ◇ D "
           f"rules in §4. Runs before any fit. Outcomes appear pooled only (missingness, zero share, "
           f"range, distribution over the whole sample), never by exposure, treatment group or period. "
           f"The last cell writes the check record `{record.name}` and stops if a check failed."),
        code("from pathlib import Path\n\nimport pandas as pd\n\n"
             f"from {_package()}.analysis import descriptives as dsc\n\n"
             "ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents] if (p / \"pyproject.toml\").exists())\n"
             "checks = []"),
        code("# The step's frame, built exactly as its fits will build it.\n"
             "df = ...  # TODO\n"
             "KEYS, UNIT, PERIOD = [\"unit\", \"year\"], \"unit\", \"year\"  # TODO\n"
             "EXPOSURE, CLUSTER = \"exposure\", \"unit\"  # TODO\n"
             "OUTCOMES = [\"outcome\"]  # TODO: shown pooled only\n"
             "NOT_OUTCOMES = [c for c in df.columns if c not in OUTCOMES]\n"
             "SERIES = [c for c in NOT_OUTCOMES if c not in [*KEYS, EXPOSURE]  # TODO: jumps in these\n"
             "          and pd.api.types.is_numeric_dtype(df[c])]"),
    ]
    for head, src in D_CHECKS:
        cells += [md(f"## {head}"), code(src)]
    rec = record.relative_to(ROOT).as_posix()
    cells += [
        md("**Reading the results.** TODO after the run: what the checks show, in words. A failed "
           "check is a surprise: stop and ask the author before any fit."),
        code("table = dsc.collect(checks)\n"
             f"dsc.write_checks(table, ROOT / \"{rec}\")\n"
             "dsc.raise_if_failed(table)\ntable"),
    ]
    return {"cells": cells, "nbformat": 4, "nbformat_minor": 5,
            "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                         "language_info": {"name": "python"}}}


def cmd_new(cfg: dict, a: argparse.Namespace) -> int:
    tmpl = ROOT / cfg["templates"]
    lines = ROOT / cfg["lines"]
    if a.kind not in SPECIAL and not (tmpl / f"{a.kind}.md").exists():
        kinds = sorted(SPECIAL | {p.stem for p in tmpl.glob("*.md")} - {"charter"})
        sys.exit(f"unknown kind '{a.kind}' (one of: {', '.join(kinds)})")
    if a.kind == "line":
        slug = _slug(a.name)
        _fill(tmpl / "charter.md", lines / slug / "README.md", line=slug, title=a.title or slug)
    elif a.kind == "source":
        _fill(tmpl / "source.md", ROOT / cfg["root"] / "data" / a.name / "README.md", key=a.name,
              title=a.title or a.name)
    elif a.kind == "design":
        # dated names: chronological, and two branches never collide on a number
        stamp = dt.date.today().strftime("%Y-%m")
        _fill(tmpl / "design.md", ROOT / cfg["root"] / "design" / f"{stamp}-{_slug(a.name)}.md",
              title=a.title or a.name)
    else:                                   # a doc inside a line
        if not (lines / a.name / "README.md").exists():
            sys.exit(f"no line '{a.name}' (python scripts/docs.py new line {a.name})")
        if a.kind in ("prespec", "note", "descriptives") and not a.extra:
            sys.exit(f"name the {a.kind}: python scripts/docs.py new {a.kind} {a.name} <name>")
        if a.kind == "descriptives":
            import json
            name = a.extra.removesuffix(".md").removeprefix("prespec-")
            spec = lines / a.name / f"prespec-{name}.md"
            if not spec.exists():
                sys.exit(f"no pre-spec {spec.relative_to(ROOT)}")
            nb, record = descriptives_paths(read_doc(spec), cfg)
            if nb.exists():
                sys.exit(f"{nb.relative_to(ROOT)} exists")
            nb.parent.mkdir(parents=True, exist_ok=True)
            nb.write_text(json.dumps(descriptives_notebook(read_doc(spec), nb, record, a.backfill),
                                     indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"created {nb.relative_to(ROOT)}")
        elif a.kind == "prespec":
            step = _next_step(lines / a.name)
            _fill(tmpl / "prespec.md", lines / a.name / f"prespec-{_slug(a.extra)}.md", line=a.name,
                  step=step, title=a.title or a.extra)
        elif a.kind == "note":
            _fill(tmpl / "note.md", lines / a.name / "notes" / f"{_slug(a.extra)}.md", line=a.name,
                  title=a.title or a.extra)
        else:
            _fill(tmpl / f"{a.kind}.md", lines / a.name / f"{a.kind}.md", line=a.name,
                  title=a.title or a.name)
    print("then: fill it in, and run python scripts/docs.py index", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    global ROOT, CONFIG
    p = argparse.ArgumentParser(prog="python scripts/docs.py", description=__doc__.split("\n\n")[0])
    p.add_argument("--root", help="repository root (default: the parent of scripts/)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="metadata, links, staleness, generated blocks")
    sub.add_parser("index", help="rewrite the generated blocks")
    sub.add_parser("board", help="read-only story board: output/board.html")
    n = sub.add_parser("new", help="a new doc from its template")
    n.add_argument("kind", help="line, prespec, note, source, design, or any template in docs/templates")
    n.add_argument("name", help="line slug, source key or design topic")
    n.add_argument("extra", nargs="?", help="prespec or note name; for descriptives, the pre-spec's")
    n.add_argument("--title")
    n.add_argument("--backfill", action="store_true",
                   help="descriptives: the notebook is written after the step's results")
    a = p.parse_args(argv)
    if a.root:
        ROOT = Path(a.root).resolve()
        CONFIG = ROOT / "docs" / "docs.toml"
    cfg = load_config()
    if a.cmd == "check":
        return cmd_check(cfg)
    if a.cmd == "index":
        return cmd_index(cfg)
    if a.cmd == "board":
        return cmd_board(cfg)
    return cmd_new(cfg, a)


if __name__ == "__main__":
    sys.exit(main())
