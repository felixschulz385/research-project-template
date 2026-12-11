---
type: index
state: current
updated: 2026-12-10
summary: "What changed in the template, and why"
---

# Changelog

- **2026-12-10.** A mandatory data-descriptives step between `confirmed` and `run`
  (`docs/workflow/prespecification.md`): new pre-specs carry `descriptives: required` and ◇ D
  rules; `docs.py new descriptives <slug> <name>` writes
  `notebooks/<slug>/descriptives/<name>.ipynb` on the checks in
  `analysis/descriptives.py` (pandas only); its last cell writes `<name>.checks.md`. The state
  `described` is new. `docs.py check` requires the notebook executed and its record passed and
  committed strictly before the commit that sets the step to run or recorded;
  `descriptives: backfill` skips the order check; older pre-specs are grandfathered, and
  projects whose `docs.toml` lacks `described` see no change. CI fetches the full history. Also
  fixed: the board crashed on the software profile, and lint errors in the docs tool tests.
  Learned in an audit: one step's pre-spec, data and results arrived in a single commit.
- **2026-12-10.** Reports to the author get one plain shape (AGENTS.md "Reporting to the
  author": where we are, what we found, what it means for the paper, what I need from you,
  details), replacing the Author Brief; gate results and audits go to the record, not the
  report. Agents commit on their own branch at the end of a step (never `main`, never
  push); where the sandbox is on, the author creates worktrees and agents start inside them. Charter summaries are written in plain words
  (`docs/conventions.md`), and the charter gains a "**Needs the author.**" paragraph. The
  board opens with "What needs you" (from that paragraph) and "The story so far".
  Learned in growth-and-temperature: the author lost the thread among gate codes and
  check-ins that were not decisions.
- **2026-11-24.** Recorded the planned move from conda to pixi as a proposed rule,
  `docs/repository/environment-pixi.md`: what replaces `environment.yml` and `conda-lock.yml`,
  the files to change, the order for existing projects, and the open HPC question. Not applied.
- **2026-11-24.** The `start-line` and `end-line` skills name the default branch from
  `AGENTS.md` instead of `main` (noise-pollution uses `master`). CI checks the skills of both
  rendered projects: the `.claude/skills` symlink, `name` equal to the folder, a non-empty
  `description`, and no leftover Jinja.
- **2026-11-24.** Added a Stata licence guard to `.githooks/` (`check-stata-license.py` in
  `pre-commit`, `scrub-stata-license.py` to strip licence lines from existing notebooks in place,
  and `tests/scripts/test_stata_license_hook.py`), and documented starting `pystata` with
  `config.init(edition, splash=False)` in `docs/repository/hooks-and-ci.md` and `AGENTS.md`.
  Learned in noise-pollution: Stata's startup banner printed the licence serial number into
  notebook outputs that reached a public repository.

- **2026-11-23.** Added Agent Skills in rendered projects (`.agents/skills/<name>/SKILL.md`,
  symlinked from `.claude/skills`, with `_preserve_symlinks: true` in `copier.yml` and an
  exception in `.gitignore`): `start-line`, `write-prespec` (research profile), `add-source`
  (pipeline projects), `end-line`, and `tidy-repo`. Documented the decision in
  `docs/workflow/agent-skills.md` and pointed `AGENTS.md` and `docs/repository/layout.md` to it.
- **2026-11-16.** Rules regrouped by concern (workflow, repository, pipeline, analysis, modules)
  without numbers; every rule with the same sections and a header; the index and the list of
  per-project choices generated. The template is a copier template (`copier copy`,
  `copier update`). New: lines of work, pre-specification, documentation by line with a checker,
  agent instructions in `AGENTS.md`, analysis code and notebooks, optional modules (HPC,
  restricted data, geospatial). Changed: a named package under `src/<package>/` with a console
  script; `conda-lock.yml` as the lock; notebooks at `notebooks/<slug>/`; dated design records;
  pre-specs ordered by their `step` field; ruff in CI; test files never import each other;
  verification specified by behaviour, not file layout; SLURM moved to its module; no analysis
  batch framework and no `src/experiments/`. Learned from running the growth-and-temperature
  project through a retirement, a fork and two successor lines.
- **2026-09-09.** First version: eleven numbered specification files.
