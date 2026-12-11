---
type: rule
state: current
updated: 2026-12-10
area: workflow
applies: research profile
summary: "Each step's rules are written and confirmed before it loads an outcome, and its data checked before any fit; changes go through a dated change log"
---

# Pre-specification

## Decision

A line runs as **steps**. Each step has a **pre-spec**, `docs/lines/<slug>/prespec-<name>.md`,
written and confirmed before anything that loads an outcome runs. Its `step` field orders it;
the file name does not. Its sections:

0. **Decisions for the author:** each open choice with a recommended option, the reasoning in
   plain language, and the decision once taken ("Decided YYYY-MM-DD: …").
1. **Questions**, block by block.
2. **Data:** samples, sources, years, anything built for the step.
3. **Specification:** outcome, regressors, fixed effects, clusters, sample.
4. **◇ Rules:** for each claim, what must hold, at what threshold, after which multiple-testing
   correction, and how a result is labelled otherwise. Construction checks (◇ G…) come first
   and load no outcome; data checks (◇ D…) follow.
5. **Outcomes**, filled in after the fits.
6. **Change log**, dated.

Life cycle: `draft → confirmed → described → run → recorded` (or `withdrawn`).

**Data descriptives.** Between `confirmed` and `run`, a notebook per step,
`notebooks/<slug>/descriptives/<prespec-name>.ipynb`, shows and checks that the processed data
the step uses is clean, before any fit. One cell per ◇ D rule, each with its threshold
as a number (`docs.py check` refuses a `…` left in a ◇ D rule once the pre-spec is confirmed):

- panel keys unique; the panel balanced, or only the gaps the pre-spec lists;
- missingness by variable and year; ranges and impossible values (negatives, a part above its
  total);
- sample flow: N after each restriction against the expected N;
- exposure: its distribution, the treated units, the clusters;
- jumps and coding breaks: period-on-period change of each series' total;
- outcomes **pooled only** (missingness, zero share, range, distribution over the whole sample),
  never split by exposure, treatment group or period. Exposure, sample and controls are shown
  in full.

The notebook's last cell writes the check record `<prespec-name>.checks.md` and raises if a check
failed. All pass: commit both with `state: described`, and the agent goes on alone. A failed
check is a surprise: stop and ask the author. The fits come in a later commit.

New pre-specs carry `descriptives: required`. A step whose results came first is
`descriptives: backfill`: its notebook (`new descriptives … --backfill`) opens by saying it was
written after the results, is checked for execution only, and the step's state is never moved
backwards. Pre-specs already run or recorded without the field are grandfathered.

**Discipline:**

- Change a rule only through the change log, with a date and a reason, and never after seeing a
  result the change could be fitted to. Checks that load no outcome may change construction
  rules; log them anyway.
- Log the implementation choices the pre-spec leaves open (multiple-testing families, support
  thresholds, how an ambiguous sentence is read) **before the first fit**.
- A step written after earlier results were seen says so and labels which blocks are
  confirmatory and which descriptive.
- Test code paths on a placebo outcome (random noise), so debugging never involves looking at
  real results.

**The record.** `docs/lines/<slug>/results.md` holds every step's outcome side by side: what is
supported, what is recorded but not to build on, what is not supported, limitations, next
steps, reproduction. It adds no estimate of its own. A derived doc (a story outline, a slide
narrative) declares `depends_on: [results.md]`.

## Why

Descriptive research with many specifications invites fitting the rules to the results. Rules
written first, labels decided in advance and a dated change log make the record auditable, by
the author as much as by a reader. Data checks written as rules and run before any fit catch
a broken panel before it becomes a result, and the commit order proves it: an audit found a
step whose pre-spec, data and results arrived in one commit. Naming pre-specs by step number made "step 4" and
`prespec-04` drift apart once a step 0 was added; the `step` field orders them instead.

## How

`python scripts/docs.py new prespec <slug> <name>` creates `prespec-<name>.md` with the next
step number; `new descriptives <slug> <name>` its descriptives notebook, whose checks come from
`<package>/analysis/descriptives.py`; `new results <slug>`, `new outline <slug>`. An optional `part:` field names the start
of a Part cell in the line's `outline.md` Structure table; `python scripts/docs.py board` groups
the steps by it and lists their open §0 decisions in `output/board.html`.

**Restricted data.** Where the hooks keep a notebook's outputs out of git, the notebook is
committed stripped and its record, with counts and shares only, is the evidence it ran.

## Per-project choices

- The multiple-testing correction used by default (Holm in the source project).

## Checked by

`scripts/docs.py check` (pre-commit and CI): an outline older than its results page fails;
generated tables order pre-specs by `step`. For pre-specs with `descriptives`: a draft,
confirmed or described one without the field fails; from `described` on, the notebook and its
record must be tracked, the notebook executed without error (or fully stripped where restricted
data applies) and no check in the record failed; with `required` and state `run` or
`recorded`, the record's first commit must come strictly before the first commit setting the
pre-spec to `run` or `recorded` (the same commit fails; a shallow clone fails, so CI fetches
the full history). Rule discipline itself is checked by review, not by code.
