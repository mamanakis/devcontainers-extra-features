## Summary

<!-- Briefly describe the feature change, fix, or maintenance update. -->

## Affected Features

- [ ] `src/<feature>` (list affected feature IDs):

## Checklist

- [ ] Bumped `"version"` in `src/<feature>/devcontainer-feature.json` for every modified feature under `src/`.
- [ ] All test scenarios use **non-EOL Linux distributions** and **non-EOL runtime defaults** per [SUPPORT.md](./SUPPORT.md).
- [ ] Ran `python3 scripts/dag.py validate --strict-ids` locally with zero errors.
- [ ] Ran `python3 scripts/sync_library_scripts.py --check`, `python3 scripts/feature_status.py readme --check`, and `python3 scripts/dag.py mermaid --check`.
- [ ] Ran `python3 -m unittest discover -s scripts -p "test_*.py"` (if CI scripts or templates changed).
