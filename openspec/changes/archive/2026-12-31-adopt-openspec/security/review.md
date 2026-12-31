Verdict: PASS

# Security review

One review of the whole diff in a session that did not write it: the permissions of the workflow, the tokens on disk, the versions that are
fixed, the instructions of the skills and of `CLAUDE.md`, the links, and secrets or private names in a public repository. No finding.

Not reviewed: the dependencies of `@fission-ai/openspec` 2.3.0, which are not fixed (see the corner cases of the design), and the settings of
the repository in GitHub.
