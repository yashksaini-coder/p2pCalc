# Contributing to P2PCalc

Welcome, and thank you for considering contributing to P2PCalc! This project is part of the **NSUT x SEETA x AIC** initiative to bring decentralized collaboration to spreadsheets using py-libp2p.

Every contribution matters — whether it's fixing a typo, reporting a bug, improving docs, or adding a new feature.

---

## Table of Contents

- [Finding Ways to Help](#finding-ways-to-help)
- [Getting Started](#getting-started)
- [Development Workflow](#development-workflow)
- [Pull Request Process](#pull-request-process)
- [Code Style](#code-style)
- [Testing](#testing)
- [AI-Generated Code Policy](#ai-generated-code-policy)
- [Security](#security)
- [Communication](#communication)

---

## Finding Ways to Help

| Label | What it means |
|---|---|
| [`good first issue`](https://github.com/yashksaini-coder/p2pcalc/labels/good%20first%20issue) | Ideal for first-time contributors — small, well-scoped tasks |
| [`help wanted`](https://github.com/yashksaini-coder/p2pcalc/labels/help%20wanted) | We'd love community help on these |
| [`bug`](https://github.com/yashksaini-coder/p2pcalc/labels/bug) | Confirmed bugs ready to be fixed |

> [!IMPORTANT]
> Please **do not** open a PR for a new feature without first discussing it in an issue. This helps avoid wasted effort and ensures alignment with the project's direction.

---

## Getting Started

### Prerequisites

- Python 3.10+
- [uv](https://docs.astral.sh/uv/) (package manager)
- [Git](https://git-scm.com/)

### Setup

1. **Fork** the repository on GitHub.

2. **Clone** your fork and configure the upstream remote:
   ```bash
   git clone https://github.com/<your-username>/p2pcalc.git
   cd p2pcalc
   git remote add upstream https://github.com/yashksaini-coder/p2pcalc.git
   ```

3. **Install** dependencies:
   ```bash
   uv sync
   ```

4. **Verify** everything works:
   ```bash
   make ci
   ```

> [!TIP]
> Run `make help` to see all available commands.

---

## Development Workflow

### Branch Naming

Create branches from `main` using these prefixes:

| Prefix | Use for |
|---|---|
| `feat/` | New features |
| `fix/` | Bug fixes |
| `docs/` | Documentation only |
| `chore/` | Refactoring, tooling, CI |

```bash
git checkout -b feat/websocket-passthrough
```

### Commit Messages

Follow [Conventional Commits](https://www.conventionalcommits.org/):

```
feat(adapter): add WebSocket passthrough for EtherCalc
fix(conflict): correct LWW tiebreak for equal timestamps
docs(readme): add architecture diagram
chore(ci): add mypy to CI pipeline
```

### Keeping Up to Date

```bash
git fetch upstream
git rebase upstream/main
```

---

## Pull Request Process

1. **Run all checks** before pushing:
   ```bash
   make ci
   ```

2. **Push** your branch and open a PR against `main`.

3. **Fill in the PR description** with:
   - Linked issue (e.g., `Closes #12`)
   - What changed and why
   - Testing instructions

4. **Keep PRs small and focused.** One concern per PR. If a refactor is needed, submit it separately from the feature.

5. All CI checks must pass before merge. A maintainer will review and provide feedback.

---

## Code Style

This project uses **ruff** for linting and formatting. Configuration lives in `pyproject.toml`.

```bash
make lint        # Check for issues
make fmt         # Auto-format
make fmt-check   # Check formatting (same as CI)
make typecheck   # Run mypy
```

Guidelines:

- Follow existing patterns in the codebase.
- Write clear function and variable names — prefer self-documenting code over comments.
- Add comments only where the logic is non-obvious.
- Keep imports sorted and unused imports removed (ruff handles this).

---

## Testing

All new functionality should include tests. The test suite lives in `tests/`.

```bash
make test        # Run all tests
```

Rules:

- Tests must be **deterministic** and **fast** (no network calls, no sleeps).
- Use **synthetic data** — never commit secrets, API keys, or credentials.
- Prefer small, focused test functions over large test classes.
- Name tests clearly: `test_<what>_<condition>_<expected>`.

```python
# Good
def test_should_apply_higher_timestamp_wins():
    ...

# Less clear
def test_conflict_1():
    ...
```

---

## AI-Generated Code Policy

We welcome contributions that use AI assistance (GitHub Copilot, Claude, ChatGPT, etc.), with these expectations:

- **You are responsible** for all code you submit — review and understand it before opening a PR.
- **AI-generated tests** must actually test meaningful behavior, not just exist for coverage.
- **Disclose** significant AI usage in your PR description if the contribution is substantial.

---

## Security

- **Never** commit credentials, API keys, private keys, or secrets.
- Report security vulnerabilities **privately** via [GitHub Security Advisories](https://github.com/yashksaini-coder/p2pcalc/security/advisories) — do not open public issues.

---

## Communication

- **Issues** — primary channel for bugs, feature requests, and discussion.
- **Pull Requests** — for code review and technical discussion.
- **libp2p Discord** → `#py-libp2p` channel — for broader questions about py-libp2p.

---

Thank you for helping make decentralized collaboration a reality!
