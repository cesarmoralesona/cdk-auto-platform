# Adopt OpenSpec

## Why

A piece of work that needs a design has no fixed place here since the first use of OpenSpec was removed on 2026-12-22. That one had grown to
418 files. This one is only the folder, one rule and one check.

## What Changes

- `openspec/config.yaml` states the constraints that the removed one held, so each new change is written with them.
- The skills of OpenSpec are in `.agents/skills/`, with links from `.claude/skills/`.
- A workflow refuses a change that is not valid.
- `CLAUDE.md` is new. It says how to work here and when a piece of work is a change.
- `.gitignore` covers the live state of an orchestrated run.

## Capabilities

### New Capabilities

- `change-workflow`: how a piece of work with a design is written, checked and closed in this repository.

### Modified Capabilities

None.

## Impact

- Files: `openspec/`, `.agents/skills/`, `.claude/skills/`, `.github/workflows/specs.yml`, `CLAUDE.md` and `.gitignore`.
- Time: less than a minute, only in a pull request that changes `openspec/`.

## Out of scope

- The changes and specifications that were removed. They stay in the history of git.
- `build.yml` and `release.yml` stay as they are.

## Consumer risk

None. No file of the package changes, and merging publishes nothing.

Ready: yes
