# Notebooks

One folder per line of work, named by the line's slug (`docs/lines/<slug>/`). Numbers run across
folders in the order the work was done. Every notebook finds the project root by searching
upward for `pyproject.toml`, so it runs from its own folder. Notebooks keep their outputs (they
are the runs of record) unless they read restricted data (`.githooks/`).

Each step's data checks live in `<slug>/descriptives/<prespec-name>.ipynb` (made by
`python scripts/docs.py new descriptives <slug> <prespec-name>`), outside the run-order
numbering. Its last cell writes `<prespec-name>.checks.md`, the record `scripts/docs.py check`
reads; commit both before the step's fits.

| Folder | Line of work | Notebooks | Record |
|---|---|---|---|
