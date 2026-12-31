# Tasks: adopt OpenSpec

- [x] 1. Generate the skills with version 2.3.0 and clean them; verify that no em dash, no secret finding and no `allowed-tools` line is left in `.agents/`.
- [x] 2. Write `openspec/config.yaml`; verify with `openspec validate --all`.
- [x] 3. Add the workflow; verify that its command fails on a requirement with no scenario, and that the job passes here.
- [x] 4. Write `CLAUDE.md` and the line of `.gitignore`; verify each rule against the code, the tests and the workflows.
