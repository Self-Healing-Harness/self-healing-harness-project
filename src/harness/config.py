from __future__ import annotations
import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).parent.parent.parent
load_dotenv(PROJECT_ROOT / ".env")
VENDOR_DIR = PROJECT_ROOT / "vendor"
MIND2WEB_DIR = VENDOR_DIR / "online-mind2web"
RESULTS_DIR = PROJECT_ROOT / "results"
EXPERIMENTS_DIR = PROJECT_ROOT / "experiments"

OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

# OpenRouter keys use the OpenAI-compatible API but require a different endpoint
# and provider-qualified model names. Explicit environment settings still win.
USING_OPENROUTER = OPENAI_API_KEY.startswith("sk-or-")
OPENAI_BASE_URL = os.environ.get(
    "OPENAI_BASE_URL",
    "https://openrouter.ai/api/v1" if USING_OPENROUTER else "",
)
DEFAULT_MODEL = "openai/gpt-4o-mini" if USING_OPENROUTER else "gpt-4o-mini"
JUDGE_MODEL = os.environ.get("JUDGE_MODEL", DEFAULT_MODEL)
AGENT_MODEL = os.environ.get("AGENT_MODEL", DEFAULT_MODEL)
SEEACT_MODEL = os.environ.get("SEEACT_MODEL", DEFAULT_MODEL)
SEEACT_GROUNDING_STRATEGY = os.environ.get("SEEACT_GROUNDING_STRATEGY", "text_choice_som")
SEEACT_HEADLESS = os.environ.get("SEEACT_HEADLESS", "true").lower() not in {"0", "false", "no"}

MAX_STEPS = 15
SCREENSHOT_WIDTH = 1280
SCREENSHOT_HEIGHT = 720
ACTION_TIMEOUT_MS = 10_000
NAVIGATION_TIMEOUT_MS = 30_000
JUDGE_SCORE_THRESHOLD = 3
JUDGE_MAX_TOKENS = int(os.environ.get("JUDGE_MAX_TOKENS", "800"))


def ensure_dirs():
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    EXPERIMENTS_DIR.mkdir(parents=True, exist_ok=True)
