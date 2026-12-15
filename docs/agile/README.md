# How we work: one tool, one board

**Tool: GitHub Projects (Kanban board).** No sprints, no extra ceremonies: a board, small stories, and CI.

## Set it up (5 minutes)
1. Push this folder to a GitHub repo. (`.env` is ignored; check that it is not in the push.)
2. Repo > **Projects** > **New project** > template **Board**. Columns: `Backlog` · `Ready` · `In progress` (limit 2 per person) · `In review` · `Done`.
3. Load the starter backlog: `gh auth login` then `bash scripts/import_backlog.sh` (creates one issue per line of `docs/agile/BACKLOG.csv`). In the project, **Add item** > pick the issues.
4. Every change is an issue (templates are in `.github/ISSUE_TEMPLATE`) and a pull request (`.github/pull_request_template.md`). GitHub Actions (`.github/workflows/ci.yml`) runs the tests on every push.

## Rules
- A story is small enough to finish in a few days. If it is bigger, split it.
- **Definition of Done**: tests pass, tried on the sample files, looks right on a phone, no secrets in the diff.
- Weekly 10-minute check: what moved to Done, what is stuck, what is next. Reorder the Backlog by priority.

`BACKLOG.csv` marks what the current version already delivers (Done) and what is honestly still to do (Todo).
