# Design: adopt OpenSpec

## Decisions

| ID | Decision | Rejected | Why |
| --- | --- | --- | --- |
| D1 | The validation is a workflow of its own | A step of `build.yml` | That one does not run for a pull request with only documents. With `openspec/` in its paths, each document would run every test and build the package |
| D2 | OpenSpec 2.3.0 | The latest one | Another version writes other skills, so the version is one decision and not a surprise |
| D3 | Nothing that was removed comes back, except the constraints of its configuration | Restore the specifications | They were removed on purpose, and the tests and `docs/` hold what the constructs do now |

## Corner cases

| Case | Severity | Test |
| --- | --- | --- |
| A pull request with only an OpenSpec change that is not valid passes CI, because nothing runs | High | Scenario "Only documents" of `change-workflow` |
| `openspec update` writes em dashes and a digest that a secret scan refuses | Low | None. `CLAUDE.md` names the skill that cleans them |
| A generated skill approves `openspec feedback`, which writes in a public repository | Low | None. The line is removed, and `CLAUDE.md` says to remove it again |
| A dependency of OpenSpec is replaced by a malicious one, because only the version of the package is fixed | Low | None. No installation script runs, the token is not on disk and can only read, and the source is public |

## Rollback

Revert the pull request. Nothing else depends on it.

## Open questions

None that change what is built.
