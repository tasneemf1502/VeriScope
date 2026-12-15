#!/usr/bin/env bash
# Creates one GitHub issue per backlog row (needs the GitHub CLI: gh auth login). Run from the repo root.
set -e
tail -n +2 docs/agile/BACKLOG.csv | while IFS=, read -r id epic story prio size status; do
  [ "$status" = "Done" ] && state="done" || state="todo"
  gh issue create --title "$story" --body "Epic: $epic · Priority: $prio · Size: $size · Status at import: $status" --label "story" >/dev/null && echo "created: $story ($state)"
done
