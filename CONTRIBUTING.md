# Contributing

Contributions are welcome. Here is how to get started.

## Setup

```bash
git clone https://github.com/your-username/iq-machine-learning.git
cd iq-machine-learning
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -e .
# For the startup project:
pip install -e iqoption_startup_project/
```

## Running Tests

```bash
# Library tests
python -m pytest tests/

# Startup project tests
python -m pytest iqoption_startup_project/tests/
```

Tests that require a live IQ Option connection will need valid credentials in `iqoption_startup_project/.env` (copy from `.env.example`).

## Making Changes

1. Fork the repo and create a branch from `master`
2. Make your changes with clear, focused commits
3. Ensure existing tests pass; add tests for new behaviour
4. Open a pull request with a description of what changed and why

## Code Style

- Python: follow PEP 8; `pylint` is configured via `pylint.rc`
- Keep functions focused and documented with a single-line docstring where the purpose is not obvious from the name
- Do not commit `.env` files or real credentials

## Reporting Issues

Open an issue on GitHub with a clear description, steps to reproduce, and the Python version and OS you are using.
