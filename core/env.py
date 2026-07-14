"""Load environment variables from a .env file into the process environment."""

from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

# Project root is one level up from this file (core/env.py -> repo root).
ENV_PATH = Path(__file__).resolve().parents[1] / ".env"


def load_env() -> None:
    """Load the repo-root .env into os.environ. Idempotent."""
    load_dotenv(ENV_PATH)
