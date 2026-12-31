# change-workflow Specification

## Purpose

How a piece of work with a design is written, checked and closed in this repository.

## Requirements

### Requirement: A piece of work with a design is an OpenSpec change

A piece of work that has a design to decide SHALL be a folder under `openspec/changes/` with its proposal, its design, its scenarios and its
tasks. A small correction SHALL need no change.

#### Scenario: A new piece of work with a design

- **WHEN** somebody starts a piece of work that has a design to decide
- **THEN** its proposal, design, scenarios and tasks are in `openspec/changes/<verb-noun>/`

#### Scenario: A small correction

- **WHEN** a pull request corrects something with no design to decide
- **THEN** it needs no folder in `openspec/changes/`

### Requirement: CI refuses a change that is not valid

CI SHALL run `openspec validate --all` in every pull request that changes `openspec/`, with the version fixed, and SHALL fail when it finds an
error.

#### Scenario: Only documents

- **WHEN** a pull request only has `.md` files and one of its requirements has no scenario
- **THEN** the workflow `Specs` fails

#### Scenario: A valid change

- **WHEN** every change and specification is valid
- **THEN** the workflow `Specs` passes
