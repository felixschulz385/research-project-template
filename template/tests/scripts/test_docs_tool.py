"""scripts/docs.py on a throwaway repository: check, index, new, staleness, collect, --root.

Works with either documentation profile: the prespec test runs only when the project has a
prespec template.
"""
import datetime as dt
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[2]
TOOL = HERE / "scripts" / "docs.py"
CONFIG = HERE / "docs" / "docs.toml"
TEMPLATES = HERE / "docs" / "templates"
FM = "---\ntype: {t}\nstate: {s}\nupdated: {u}\nsummary: x\n{extra}---\n\n# {title}\n"


def _run(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(repo / "scripts" / "docs.py"), *args],
                          cwd=repo, capture_output=True, text=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "scripts").mkdir()
    shutil.copy(TOOL, tmp_path / "scripts" / "docs.py")
    (tmp_path / "docs").mkdir()
    cfg = re.sub(r"extra = \[.*?\]\n", 'extra = ["README.md"]\n', CONFIG.read_text(), flags=re.S)
    cfg = re.sub(r"notebooks = \[.*?\]\n", "notebooks = []\n", cfg, flags=re.S)
    (tmp_path / "docs" / "docs.toml").write_text(cfg)
    shutil.copytree(TEMPLATES, tmp_path / "docs" / "templates")
    (tmp_path / "README.md").write_text("# X\n\n<!-- docs:begin lines -->\n<!-- docs:end -->\n")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    return tmp_path


def test_new_line_index_check(repo: Path):
    assert _run(repo, "new", "line", "demo", "--title", "Demo line").returncode == 0
    assert _run(repo, "new", "note", "demo", "first check").returncode == 0
    r = _run(repo, "check")
    assert r.returncode == 1 and "generated block out of date" in r.stdout
    assert _run(repo, "index").returncode == 0
    r = _run(repo, "check")
    assert r.returncode == 0, r.stdout
    assert "[Demo line](docs/lines/demo/)" in (repo / "README.md").read_text()
    assert "(notes/first-check.md)" in (repo / "docs/lines/demo/README.md").read_text()


@pytest.mark.skipif(not (TEMPLATES / "prespec.md").exists(), reason="no prespec template")
def test_prespec_steps_order_the_table(repo: Path):
    _run(repo, "new", "line", "demo")
    assert _run(repo, "new", "prespec", "demo", "zeta step").returncode == 0
    assert _run(repo, "new", "prespec", "demo", "alpha step").returncode == 0
    assert "step: 2" in (repo / "docs/lines/demo/prespec-alpha-step.md").read_text()
    _run(repo, "index")
    charter = (repo / "docs/lines/demo/README.md").read_text()
    assert charter.index("prespec-zeta-step") < charter.index("prespec-alpha-step")   # by step


def test_check_catches_problems(repo: Path):
    _run(repo, "new", "line", "demo")
    notes = repo / "docs/lines/demo/notes"
    notes.mkdir(parents=True)
    extra = "line: demo\n"
    (notes / "base.md").write_text(FM.format(t="note", s="current", u="2999-01-01", extra=extra,
                                             title="Base") + "\n[gone](nowhere.md)\n")
    (notes / "derived.md").write_text(FM.format(t="note", s="current", u="2026-01-01",
                                                extra=extra + "depends_on: [base.md]\n", title="D"))
    ch = repo / "docs/lines/demo/README.md"
    ch.write_text(ch.read_text().replace("state: proposed", "state: finished"))
    (repo / "docs/lines/orphan").mkdir()
    (repo / "docs/lines/orphan/x.md").write_text("# no front matter\n")
    out = _run(repo, "check").stdout
    assert "derived.md: stale" in out
    assert "broken link 'nowhere.md'" in out
    assert "state 'finished' not allowed for charter" in out
    assert "docs/lines/orphan: no charter" in out
    assert "orphan/x.md: no front matter" in out


def test_design_names_collect_and_root(repo: Path, tmp_path_factory):
    assert _run(repo, "new", "design", "storage layout").returncode == 0
    stamp = dt.date.today().strftime("%Y-%m")
    rec = repo / f"docs/design/{stamp}-storage-layout.md"
    assert rec.exists()
    rec.write_text(rec.read_text() + "\n## Per-project choices\n\n- pick a [format](../other.md)\n")
    (repo / "docs/other.md").write_text(FM.format(t="index", s="current", u="2026-01-01", extra="",
                                                  title="Other"))
    (repo / "docs/choices.md").write_text(
        FM.format(t="index", s="current", u="2026-01-01", extra="", title="Choices")
        + "\n<!-- docs:begin collect section=per-project-choices dir=design -->\n<!-- docs:end -->\n")
    _run(repo, "index")
    text = (repo / "docs/choices.md").read_text()
    assert "- pick a [format](other.md)" in text and f"design/{stamp}-storage-layout.md" in text
    other = tmp_path_factory.mktemp("elsewhere")
    r = subprocess.run([sys.executable, str(repo / "scripts/docs.py"), "--root", str(repo), "check"],
                       cwd=other, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout


def _docs_module(repo: Path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("docs_tool", repo / "scripts" / "docs.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod    # dataclasses resolves annotations through it
    spec.loader.exec_module(mod)
    return mod


def test_board_open_decisions_and_parts(repo: Path):
    d = _docs_module(repo)
    body = ("# T\n\n## 0. Decisions for the author\n\n"
            "1. **A.** Recommended: x. **Decided 2026-11-26:** yes.\n"
            "2. **B.** Recommended: y.\n   **Decided:** as recommended (2026-11-26).\n"
            "3. **C.** Recommended: z. **Decided:** …\n\n## 1. Questions\n")
    assert [i.split(".")[0] for i in d.open_decisions(body)] == ["**C"]
    parts = [("Lead 3: enforcement", "r"), ("Consequences: health", "r")]
    assert d.part_index("Lead 3", parts) == 0 and d.part_index("Consequences", parts) == 1
    assert d.part_index("Lead 9", parts) is None and d.part_index("", parts) is None


def test_board_charter_and_evidence(repo: Path, tmp_path: Path):
    d = _docs_module(repo)
    charter = ("**State.** Active.\nSecond line.\n\n| Part | Status | Main result | Evidence |\n|---|---|---|---|\n"
               "| Lead 1: price | done | No response | E10, E11 |\n\n**Next:** open items:\n\n"
               "- one\n  continued\n- two\n\n**Branch.** x\n")
    assert d.charter_rows(charter) == [["Lead 1: price", "done", "No response", "E10, E11"]]
    assert d._para(charter, "State") == "Active. Second line."
    assert d._bullets_after(charter, "Next") == ["one continued", "two"]
    (tmp_path / "results.md").write_text("### E1. First\n\nsee [x](prespec-a.md)\n\n### E2. Second\n\nother\n")
    ev = d.evidence(tmp_path)
    assert {k: t for k, (t, _) in ev.items()} == {"E1": "First", "E2": "Second"}
    spec = d.Doc(path=tmp_path / "prespec-a.md", body="**Status.** Recorded; see results.md (E2).\n")
    assert d.own_evidence(spec, ev) == ["E1"]      # a linking section wins over Status refs
    spec.path = tmp_path / "prespec-b.md"
    assert d.own_evidence(spec, ev) == ["E2"]
    assert d._md("**a** < `b` [c](d.md)") == "<b>a</b> &lt; <code>b</code> c"


@pytest.mark.skipif(not (TEMPLATES / "prespec.md").exists(), reason="no prespec template")
def test_board_writes_escaped_html(repo: Path):
    _run(repo, "new", "line", "demo", "--title", "Demo line")
    _run(repo, "new", "prespec", "demo", "alpha", "--title", "a < b")
    r = _run(repo, "board")
    assert r.returncode == 0, r.stderr
    page = (repo / "output" / "board.html").read_text()
    assert "a &lt; b" in page and "a < b" not in page and "Other storylines" in page


def test_board_overview_needs_the_author(repo: Path):
    _run(repo, "new", "line", "demo", "--title", "Demo line")
    ch = repo / "docs/lines/demo/README.md"
    assert "**Needs the author.** None." in ch.read_text()

    def needs() -> str:
        assert _run(repo, "board").returncode == 0
        page = (repo / "output" / "board.html").read_text()
        return page.split("<h3>What needs you</h3>")[1].split("<h3>The story so far</h3>")[0]

    assert "Nothing: no open decisions." in needs()
    ch.write_text(ch.read_text().replace(
        "**Needs the author.** None.", "**Needs the author.** Two choices before the first fit:\n\n"
        "- which sample\n  to use\n- clustering level\n"))
    got = needs()
    assert "Demo line" in got and "<li>which sample to use</li>" in got and "<li>clustering level</li>" in got
    assert "<!--" not in got


def test_index_lists_a_conflicted_doc_once(repo: Path):
    """During a merge, git ls-files lists a conflicted file once per stage; index must not."""
    def g(*a: str) -> None:
        _git(repo, *a)
    _run(repo, "new", "line", "demo", "--title", "Demo line")
    _run(repo, "new", "note", "demo", "first check")
    _run(repo, "index")
    g("add", "-A")
    g("commit", "-qm", "base")
    g("branch", "side")
    note = repo / "docs/lines/demo/notes/first-check.md"
    note.write_text(note.read_text() + "\nmain\n")
    g("commit", "-qam", "main")
    g("checkout", "-q", "side")
    note.write_text(note.read_text() + "\nside\n")
    g("commit", "-qam", "side")
    g("checkout", "-q", "-")
    assert subprocess.run(["git", "merge", "side"], cwd=repo, capture_output=True).returncode != 0
    assert _run(repo, "index").returncode == 0
    assert (repo / "docs/lines/demo/README.md").read_text().count("(notes/first-check.md)") == 1


def _git(repo: Path, *a: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=repo, check=True,
                   capture_output=True)


def _describe(repo: Path, spec: Path, mode: str = "required", state: str = "described",
              failed: bool = False, ran: bool = True) -> None:
    """Set the pre-spec's field and state; write its descriptives notebook as if executed, and its record."""
    import json
    text = re.sub(r"^descriptives: .*$", f"descriptives: {mode}", spec.read_text(), flags=re.M)
    text = re.sub(r"^- \*\*◇ D\d+.*$", lambda m: m.group(0).replace("…", "1"), text, flags=re.M)
    spec.write_text(re.sub(r"^state: .*$", f"state: {state}", text, flags=re.M))
    nb = repo / "notebooks/demo/descriptives/alpha.ipynb"
    if not nb.exists():
        assert _run(repo, "new", "descriptives", "demo", "alpha").returncode == 0
    book = json.loads(nb.read_text())
    code = [c for c in book["cells"] if c["cell_type"] == "code"]
    for i, c in enumerate(code, 1):
        c["execution_count"] = i if ran or i == 1 else None
    nb.write_text(json.dumps(book))
    nb.with_name("alpha.checks.md").write_text(f"| Check | Detail | Passed |\n|---|---|---|\n"
                                               f"| keys | 0 | {'no' if failed else 'yes'} |\n")
    _run(repo, "index")


def _set_state(repo: Path, spec: Path, state: str) -> None:
    spec.write_text(re.sub(r"^state: .*$", f"state: {state}", spec.read_text(), flags=re.M))
    _run(repo, "index")


@pytest.mark.skipif(not (TEMPLATES / "prespec.md").exists(), reason="no prespec template")
def test_descriptives_notebook_and_order(repo: Path, tmp_path_factory):
    _run(repo, "new", "line", "demo")
    _run(repo, "new", "prespec", "demo", "alpha")
    _run(repo, "index")
    spec = repo / "docs/lines/demo/prespec-alpha.md"
    assert "descriptives: required" in spec.read_text()
    assert _run(repo, "check").returncode == 0                      # draft: nothing to show yet
    _set_state(repo, spec, "confirmed")
    assert "has no number yet" in _run(repo, "check").stdout       # thresholds before confirming
    _describe(repo, spec)
    nb = repo / "notebooks/demo/descriptives/alpha.ipynb"
    assert "prespec-alpha.md" in nb.read_text() and "Backfill" not in nb.read_text()
    assert "is not tracked" in _run(repo, "check").stdout
    _git(repo, "add", "-A")
    assert _run(repo, "check").returncode == 0, _run(repo, "check").stdout
    _git(repo, "commit", "-qm", "descriptives")
    _set_state(repo, spec, "recorded")                                    # the upcoming commit sets it
    assert _run(repo, "check").returncode == 0
    _git(repo, "commit", "-qam", "results")
    r = _run(repo, "check")
    assert r.returncode == 0, r.stdout                              # descriptives came first
    shallow = tmp_path_factory.mktemp("shallow")
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{repo}", str(shallow)], check=True)
    assert "shallow clone" in _run(shallow, "check").stdout        # no history: fail, not pass


@pytest.mark.skipif(not (TEMPLATES / "prespec.md").exists(), reason="no prespec template")
def test_descriptives_same_commit_fails_backfill_passes(repo: Path):
    _run(repo, "new", "line", "demo")
    _run(repo, "new", "prespec", "demo", "alpha")
    _run(repo, "index")
    spec = repo / "docs/lines/demo/prespec-alpha.md"
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "draft")
    _describe(repo, spec, state="recorded")
    _git(repo, "add", "-A")
    assert "is in no commit yet" in _run(repo, "check").stdout     # pre-commit: same commit
    _git(repo, "commit", "-qm", "pre-spec, data checks and results at once")
    assert "does not come before" in _run(repo, "check").stdout
    _describe(repo, spec, mode="backfill", state="recorded")
    assert _run(repo, "check").returncode == 0                      # backfill: no order check
    _describe(repo, spec, mode="backfill", state="recorded", failed=True)
    assert "a data check failed" in _run(repo, "check").stdout
    _describe(repo, spec, mode="backfill", state="recorded", ran=False)
    assert "not every code cell ran" in _run(repo, "check").stdout


@pytest.mark.skipif(not (TEMPLATES / "prespec.md").exists(), reason="no prespec template")
def test_descriptives_field_grandfathering_and_backfill_cell(repo: Path):
    _run(repo, "new", "line", "demo")
    _run(repo, "new", "prespec", "demo", "alpha")
    _run(repo, "index")
    spec = repo / "docs/lines/demo/prespec-alpha.md"
    spec.write_text(re.sub(r"^descriptives: .*\n", "", spec.read_text(), flags=re.M))
    assert "missing 'descriptives'" in _run(repo, "check").stdout   # new steps must carry it
    _set_state(repo, spec, "recorded")
    assert _run(repo, "check").returncode == 0                      # older steps: grandfathered
    assert _run(repo, "new", "descriptives", "demo", "prespec-alpha.md", "--backfill").returncode == 0
    assert "**Backfill.**" in (repo / "notebooks/demo/descriptives/alpha.ipynb").read_text()


@pytest.mark.skipif(not (TEMPLATES / "prespec.md").exists(), reason="no prespec template")
def test_descriptives_notebook_itself_must_come_first(repo: Path):
    """A record committed early does not cover a notebook first committed with the results."""
    _run(repo, "new", "line", "demo")
    _run(repo, "new", "prespec", "demo", "alpha")
    spec = repo / "docs/lines/demo/prespec-alpha.md"
    _describe(repo, spec)
    nb = repo / "notebooks/demo/descriptives/alpha.ipynb"
    _git(repo, "add", "-A")
    _git(repo, "rm", "-q", "--cached", str(nb))
    _git(repo, "commit", "-qm", "record only")
    _set_state(repo, spec, "recorded")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "notebook and results")
    out = _run(repo, "check").stdout
    assert "alpha.ipynb (first commit" in out and "alpha.checks.md (first commit" not in out


@pytest.mark.skipif(not (TEMPLATES / "prespec.md").exists(), reason="no prespec template")
def test_descriptives_stripped_only_with_restricted_data(repo: Path):
    import json
    _run(repo, "new", "line", "demo")
    _run(repo, "new", "prespec", "demo", "alpha")
    spec = repo / "docs/lines/demo/prespec-alpha.md"
    _describe(repo, spec)
    nb = repo / "notebooks/demo/descriptives/alpha.ipynb"
    book = json.loads(nb.read_text())
    for c in book["cells"]:
        if c["cell_type"] == "code":
            c["execution_count"], c["outputs"] = None, []
    nb.write_text(json.dumps(book))
    _git(repo, "add", "-A")
    assert "not every code cell ran" in _run(repo, "check").stdout    # no restricted data
    (repo / ".githooks").mkdir()
    (repo / ".githooks/restricted-patterns.txt").write_text("# sources\nvendor_db\n")
    r = _run(repo, "check")
    assert r.returncode == 0, r.stdout                                # stripped by the hooks
