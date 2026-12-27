# Contributing to ARRC 2.2

Thank you for considering a contribution to ARRC 2.2! This document describes
how to contribute to the project.

## Code of conduct

By participating, you agree to abide by the [Code of Conduct](CODE_OF_CONDUCT.md).
Please be respectful and constructive in all interactions.

## How to contribute

### 1. Fork and clone

```bash
git clone https://github.com/dagi9/ARRC.git
cd ARRC
```

### 2. Create a feature branch

Always branch from `main`:

```bash
git checkout -b feature/your-feature-name
```

### 3. Set up the development environment

```bash
# System dependencies (Linux Mint)
sudo apt update
sudo apt install -y redis-server python3 python3-venv python3-pip

# Python dependencies
python3 -m pip install fastapi uvicorn httpx redis pyyaml python-dotenv litellm

# Configure environment (copy template, never commit .env with real secrets)
cp config/env.example .env
# Edit .env as needed
```

### 4. Make your changes

- Follow the existing code style and conventions in `arrc/core/`
- Do not create duplicate task managers, artifact stores, orchestrators, schedulers, or QA systems
- Extend existing components rather than duplicating them
- Preserve the strict $0 inference policy (no paid inference, no paid fallback)
- Preserve the seven-agent maximum (including the orchestrator)
- Do not modify production model routing
- Do not introduce Docker, Kubernetes, local inference, or unnecessary dependencies

### 5. Add tests

All new functionality must include tests. Tests must:

- Use isolated temporary databases and workspaces
- Not consume API credits or require live provider inference
- Use mocked providers or deterministic fixtures wherever possible
- Not weaken existing tests

### 6. Run the test suite

```bash
# Core regression
python3 tests/test_core.py

# M6.7 (agent execution intelligence)
python3 tests/test_m67.py

# M6.8 (swarm reliability)
python3 tests/test_m68.py

# Integration
python3 tests/test_integration.py
```

### 7. Submit a pull request

- Open a pull request against `main`
- Describe the change and the problem it solves
- Reference any related issues
- Ensure all relevant tests pass

## Licensing

All contributions are licensed under the Apache License 2.0. By contributing,
you agree that your contributions are made under the terms of the Apache
License 2.0.

## Questions

Open an issue in the repository for questions or discussion.
