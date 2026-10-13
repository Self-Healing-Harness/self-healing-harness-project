#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
VENDOR_DIR="$PROJECT_ROOT/vendor"
DATA_DIR="$PROJECT_ROOT/data"
SEEACT_DIR="$VENDOR_DIR/SeeAct"
SEEACT_COMMIT="2434627b196b33d1b0668a418188dd2f348883bb"

echo "=== Self-Healing Harness: Setup ==="

PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! "$PYTHON_BIN" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
    if command -v uv >/dev/null 2>&1; then
        echo "Python 3.11+ not found in the current interpreter; creating .venv with uv..."
        uv venv --seed --python 3.11 "$PROJECT_ROOT/.venv"
        PYTHON_BIN="$PROJECT_ROOT/.venv/bin/python"
    else
        echo "ERROR: Browser Use requires Python 3.11+. Install it or install uv (https://docs.astral.sh/uv/)." >&2
        exit 1
    fi
fi

echo "Using $($PYTHON_BIN --version) at $PYTHON_BIN"

# Clone Online-Mind2Web if not already present
if [ ! -d "$VENDOR_DIR/online-mind2web" ]; then
    echo "Cloning Online-Mind2Web..."
    mkdir -p "$VENDOR_DIR"
    git clone https://github.com/OSU-NLP-Group/Online-Mind2Web.git "$VENDOR_DIR/online-mind2web"
else
    echo "Online-Mind2Web already cloned."
fi

# Clone and pin the selected SeeAct baseline.
if [ ! -d "$SEEACT_DIR/.git" ]; then
    echo "Cloning SeeAct baseline..."
    git clone https://github.com/OSU-NLP-Group/SeeAct.git "$SEEACT_DIR"
fi
echo "Pinning SeeAct to $SEEACT_COMMIT..."
git -C "$SEEACT_DIR" fetch --depth 1 origin "$SEEACT_COMMIT"
git -C "$SEEACT_DIR" checkout --detach "$SEEACT_COMMIT"

# Create task list from human labels if not already present
if [ ! -f "$DATA_DIR/task_list.json" ]; then
    LABELS="$VENDOR_DIR/online-mind2web/data/evaluation_results/online_mind2web_evaluation_results/human_label.json"
    if [ -f "$LABELS" ]; then
        echo "Extracting task list from human_label.json..."
        "$PYTHON_BIN" -c "
import json, sys
with open('$LABELS') as f:
    data = json.load(f)
tasks = []
if isinstance(data, dict):
    for tid, entry in data.items():
        tasks.append({'task_id': tid, 'task': entry.get('task', entry.get('confirmed_task','')), 'website': entry.get('website', entry.get('start_url',''))})
elif isinstance(data, list):
    for entry in data:
        tasks.append({'task_id': entry.get('task_id',''), 'task': entry.get('task', entry.get('confirmed_task','')), 'website': entry.get('website', entry.get('start_url',''))})
with open('$DATA_DIR/task_list.json', 'w') as f:
    json.dump(tasks, f, indent=2)
print(f'Extracted {len(tasks)} tasks to data/task_list.json')
"
    else
        echo "NOTE: human_label.json not found. Copying sample task list."
        cp "$DATA_DIR/task_list_sample.json" "$DATA_DIR/task_list.json"
        echo "Created data/task_list.json with 2 sample tasks."
        echo "For full benchmark, populate data/task_list.json from the Online-Mind2Web website."
    fi
fi

# Install project in editable mode
echo "Installing project dependencies..."
"$PYTHON_BIN" -m pip install -e "$PROJECT_ROOT[dev]"

# Install the pinned SeeAct package without its outdated strict dependency pins.
# Compatible dependency versions are managed by this project's pyproject.toml.
echo "Installing pinned SeeAct package..."
"$PYTHON_BIN" -m pip install --no-deps -e "$SEEACT_DIR/seeact_package"

# Install Playwright browsers
echo "Installing Playwright Chromium..."
"$PYTHON_BIN" -m playwright install chromium

# Check environment variables
echo ""
echo "=== Environment Check ==="
if [ -z "${OPENAI_API_KEY:-}" ]; then
    echo "WARNING: OPENAI_API_KEY is not set. Required for baseline agent and WebJudge."
    echo "  export OPENAI_API_KEY=your-key-here"
else
    echo "OPENAI_API_KEY: set"
fi

if [ -z "${ANTHROPIC_API_KEY:-}" ]; then
    echo "NOTE: ANTHROPIC_API_KEY is not set. Needed for Phase 4 (LLM-assisted repair)."
else
    echo "ANTHROPIC_API_KEY: set"
fi

echo ""
echo "=== Setup complete ==="
echo ""
echo "Task list: $($PYTHON_BIN -c "import json; print(len(json.load(open('$DATA_DIR/task_list.json'))))" 2>/dev/null || echo '?') tasks in data/task_list.json"
"$PYTHON_BIN" "$PROJECT_ROOT/scripts/run_seeact_task.py" --check
"$PYTHON_BIN" "$PROJECT_ROOT/scripts/run_browser_use_task.py" --check
echo ""
echo "Next steps:"
echo "  python3 scripts/run_seeact_task.py --check    # verify pinned SeeAct"
echo "  python3 scripts/run_seeact_task.py             # run one baseline task + WebJudge"
echo "  python3 scripts/run_browser_use_task.py        # run one Browser Use comparison + WebJudge"
echo "  python3 scripts/run_single_task.py --list      # list available tasks"
