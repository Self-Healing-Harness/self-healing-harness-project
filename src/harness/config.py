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

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "") or OPENROUTER_API_KEY
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

# OpenRouter keys use the OpenAI-compatible API but require a different endpoint
# and provider-qualified model names. Explicit environment settings still win.
USING_OPENROUTER = bool(OPENROUTER_API_KEY) or OPENAI_API_KEY.startswith("sk-or-")
OPENROUTER_API_KEY = OPENROUTER_API_KEY or (OPENAI_API_KEY if USING_OPENROUTER else "")
OPENAI_BASE_URL = os.environ.get(
    "OPENAI_BASE_URL",
    "https://openrouter.ai/api/v1" if USING_OPENROUTER else "",
)
DEFAULT_MODEL = "openai/gpt-4o-mini" if USING_OPENROUTER else "gpt-4o-mini"
JUDGE_MODEL = os.environ.get("JUDGE_MODEL", DEFAULT_MODEL)
FAILURE_CLASSIFIER_MODEL = os.environ.get("FAILURE_CLASSIFIER_MODEL", JUDGE_MODEL)
CLASSIFICATION_ENGINE = os.environ.get("CLASSIFICATION_ENGINE", "pi_jev")
JEV_MODEL = os.environ.get("JEV_MODEL", "typesafe/jev-1.13")
PI_CLASSIFIER_PROVIDER = os.environ.get("PI_CLASSIFIER_PROVIDER", "openai-codex")
PI_CLASSIFIER_MODEL = os.environ.get("PI_CLASSIFIER_MODEL", "gpt-5.6-sol")
AGENT_MODEL = os.environ.get("AGENT_MODEL", DEFAULT_MODEL)
SEEACT_MODEL = os.environ.get("SEEACT_MODEL", DEFAULT_MODEL)
BROWSER_USE_MODEL = os.environ.get("BROWSER_USE_MODEL", DEFAULT_MODEL)
SEEACT_GROUNDING_STRATEGY = os.environ.get("SEEACT_GROUNDING_STRATEGY", "text_choice_som")
# Keep both browser agents visible by default so runs can be observed live.
# Set either variable to true (or pass --headless to a task runner) for CI.
SEEACT_HEADLESS = os.environ.get("SEEACT_HEADLESS", "false").lower() in {"1", "true", "yes"}
BROWSER_USE_HEADLESS = os.environ.get("BROWSER_USE_HEADLESS", "false").lower() in {"1", "true", "yes"}

# Freeze stochastic sampling across every direct model call for reproducibility.
MODEL_TEMPERATURE = 0.0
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
