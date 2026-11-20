# Contributing

How the five of us work in this repository.

## Before you start

1. Read the [Project Blueprint](docs/PROJECT_BLUEPRINT.md) and the
   [Technical Design](docs/TECHNICAL_DESIGN.md).
2. Find your role and directories in [Team Roles](docs/TEAM_ROLES.md).
3. Clone the repository and make sure `git config user.name` and
   `git config user.email` match your GitHub account, so your commits are
   attributed to you.

## Branches

`main` always works. Nobody pushes to it directly.

Create a branch per piece of work, named `<area>/<short-description>`:

```
git switch main
git pull
git switch -c ingestion/geocoding-match-rule
```

Areas: `ingestion`, `sql`, `platform`, `quality`, `analysis`, `docs`.

## Pull requests

- Open a pull request into `main` when a piece works on your machine. Small
  pull requests get reviewed faster than large ones.
- Say what changed and how you checked it.
- One teammate reviews before merging. The project lead merges.
- If you need to change a file in someone else's directory, tell them first or
  ask them to review.

## Commits

- One purpose per commit.
- Subject line in the imperative, under about 70 characters:
  `Add retry with backoff to the HTTP client`.
- Never commit `.env`, credentials, or database files.

## Changing the design

The table definitions in the Technical Design are what lets us work in
parallel. If your work needs a column, table, or config key that is not there,
open a pull request that updates the document first, so the people who depend
on it see the change before the code lands.

## Schema changes

Add a new numbered file in `sql/ddl/`. Do not edit a file that has already been
merged; other people's databases have already applied it.
