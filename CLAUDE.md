# cdk-auto-platform

A public Python library of AWS CDK constructs, published on PyPI. The code is in `src/cdk_auto_platform/`, and `docs/` explains the packages and how
to adopt them.

## How we work here

- Conversation in the owner's language, repository in English. No em dash anywhere.
- **The template is the API.** A logical id or a property that changes breaks the stacks of the consumers. The snapshots of `tests/snapshots/`
  hold it: write them again (`UPDATE_SNAPSHOTS=1`) only for a change that is meant, and say it in `src/CHANGELOG.md` with its migration.
- A parameter that is not valid raises `ValueError` at synth, with a message that says what to do. No `assert`: `python -O` removes it.
- This repository is public: no secret, account id, domain or name of a private product.
- Before a pull request: `python -m pytest`, `ruff check .` and `ruff format --check .`.
- Merging to `main` publishes nothing. The workflow `Create Release` does, and the owner starts it.

## A piece of work with a design is an OpenSpec change

What has a design to decide is a folder in `openspec/changes/<verb-noun>/`: a proposal, a design with each decision and the alternative
rejected, scenarios and tasks. A small correction is only a pull request.

- `/ltzvf-engineering:sdlc-start` refines an idea into a change, and `/ltzvf-engineering:sdlc-build` builds it when its proposal says
  `Ready: yes`. Where they differ from this file, this file wins: nothing here deploys, so there is no dev to check.
- A box of `tasks.md` is ticked in the pull request that does the work, and that same pull request archives the change.
- CI runs `openspec validate --all` in every pull request that changes `openspec/`.
- The skills in `.agents/skills/` are generated. After an `openspec update`, clean them as the skill `init-repo-ltzvf-openspec` says: the text
  has em dashes, and the line `allowed-tools: Bash(openspec:*)` approves `openspec feedback`, which writes in a public repository.
- The changes and specifications from before 2026-12-22 were removed on purpose. They are in the history of git.
