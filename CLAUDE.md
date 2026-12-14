# Project rules: Disclosure Propagation thesis

- Before changing anything, read `README.md`, `docs/spec.md` and `CONTEXT.md`; use the glossary terms exactly, in code names as well as in prose.
- The scope is locked by `docs/adr/0022-lean-scope.md`. Build deferred items from `docs/future-work.md` only when the author asks, and keep the extension points of spec section 14.1 intact.
- Where the spec and an ADR disagree, the ADR wins and the spec must be fixed. Keep `docs/courses/*.md` and the README status in step with the code.
- Thesis notes: whenever implementation produces something the thesis will need, append it to `docs/thesis/notes.md` under the chapter it serves, dated. That includes a design decision and its reason, a number (coverage, accuracy, counts, timings), a surprising fact about the data, an approach that failed and why, a figure idea or a reference.
- Course components stay separable: `apps/mobile/` (Smart Mobile Applications), `apps/mobile/src/ambient/` (Ambient Intelligence) and `src/disprop/forecast/` (Applied Machine Learning).
- Point-in-time discipline: every table carries Knowledge time, every as-of query filters on it, and the leakage tests must pass.
- No outcome (Transfer, Drift, Source reaction) is joined to Events in analysis code before the Pre-registration tag exists.
- Data never goes into git (`data/` is ignored), except the Gold set's drawn sample and labels under `gold/` (ADR-0023); secrets live in `.env`, and all data licenses are personal-use.
- Python: uv, ruff, pyright and pytest; run `uv run ruff check`, `uv run ruff format --check`, `uv run pyright` and `uv run pytest` before committing.
- Commits: brief messages, no co-author lines; push only when the author asks, and only `main` and the branches under review.
- `main` is protected on GitHub: it is never force-pushed or deleted, and a pull request merges with a merge commit once CI passes.
- The repository is public under the MIT license: no data (the Gold set's sample and labels aside), secrets, local paths or names of the author's machines in any commit.
