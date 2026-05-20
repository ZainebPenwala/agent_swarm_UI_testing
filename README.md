# swarm-tester

An AI agent swarm that tests UIs by simulating real user personas. Point it at any URL and it launches N Playwright browsers in parallel, each driven by an LLM with a distinct personality. Agents browse, probe, and try to break things — then emit a markdown bug report and auto-generated `pytest-playwright` test files.

## What it does

- Spawns **6 built-in personas** (or any subset), each with a different testing strategy
- Each agent operates a real Chromium browser via Playwright and perceives the page through its **accessibility tree + screenshots** (not raw HTML)
- Agents call structured tools: `navigate`, `click`, `type_text`, `press_key`, `scroll`, `take_snapshot`, `observe`, `report_bug`, `finish`
- A live **web dashboard** at `http://localhost:8000` shows each agent's current screenshot and action log in real time
- At the end, outputs:
  - `runs/<run_id>/report.md` — bug report with severity, reproduction steps, and screenshots
  - `runs/<run_id>/generated_tests/test_<persona>.py` — runnable `pytest-playwright` test files

## Installation

**Requirements:** Python 3.10+, pip

```bash
git clone <repo>
cd swarm-tester
pip install -e ".[dev]"
playwright install chromium
```

Copy and fill in your API keys:

```bash
cp .env.example .env
# Edit .env — at minimum, add ANTHROPIC_API_KEY or OPENAI_API_KEY
```

## Quickstart

```bash
# Test a URL with all 6 personas, 30 steps each, dashboard on
swarm test https://example.com

# Use only 2 specific personas, 15 steps, GPT-4o
swarm test https://example.com --personas edge_case_tester,curious_explorer --steps 15 --model gpt-4o

# Disable the live dashboard
swarm test https://example.com --no-dashboard

# Run with visible browsers (non-headless)
swarm test https://example.com --no-headless
```

The dashboard opens automatically at `http://localhost:8000`. When all agents finish, the terminal prints the report path and a table of bugs found.

## Built-in Personas

| Slug | Name | Strategy |
| --- | --- | --- |
| `curious_explorer` | Curious Explorer | Clicks everything, follows links 2–3 levels deep, looks for broken pages |
| `impatient_speedrunner` | Impatient Speedrunner | Rapid double-clicks, skips steps, tests back/forward navigation mid-flow |
| `confused_first_timer` | Confused First-Timer | Wrong data types in fields, ignores labels, triggers poor error messages |
| `edge_case_tester` | Edge-Case Tester | Empty submits, 500-char strings, XSS payloads, unicode, SQL injection patterns |
| `mobile_user` | Mobile User | iPhone 14 viewport, checks touch targets and mobile layout |
| `accessibility_user` | Accessibility User | Keyboard-only navigation, audits ARIA labels, alt text, focus indicators |

## CLI Reference

```
swarm test <url> [OPTIONS]

  --agents    -n   Number of agents (0 = all personas, default: 0)
  --steps     -s   Max steps per agent (default: 30)
  --model     -m   LLM model string (default: claude-sonnet-4-5)
  --personas  -p   Comma-separated persona slugs to use
  --port           Dashboard port (default: 8000)
  --no-dashboard   Disable live dashboard
  --no-headless    Show browser windows
  --runs-dir       Directory for run artifacts (default: ./runs)
  --timeout        Max total run time in seconds (default: 600)
  --verbose   -v   Debug logging

swarm report <run-dir>   Re-generate report.md for a past run
swarm personas           List all built-in personas
```

## Supported Models

Uses [LiteLLM](https://github.com/BerriAI/litellm) under the hood — any model string it supports will work.

| Flag | Provider | Env var needed |
| --- | --- | --- |
| `claude-sonnet-4-5` | Anthropic | `ANTHROPIC_API_KEY` |
| `claude-3-5-sonnet` | Anthropic | `ANTHROPIC_API_KEY` |
| `gpt-4o` | OpenAI | `OPENAI_API_KEY` |
| `gpt-4o-mini` | OpenAI | `OPENAI_API_KEY` |
| `gpt-5` | OpenAI | `OPENAI_API_KEY` |

## Output structure

```
runs/
└── <run_id>/
    ├── report.md              ← bug report with screenshots
    ├── screenshots/
    │   ├── curious_explorer/
    │   └── edge_case_tester/
    ├── curious_explorer.jsonl ← raw event trace (JSON-lines)
    ├── edge_case_tester.jsonl
    └── generated_tests/
        ├── conftest.py
        ├── test_curious_explorer.py
        └── test_edge_case_tester.py
```

## Running generated tests

After a swarm run, the generated tests can be run with standard pytest:

```bash
pip install pytest-playwright
playwright install chromium

cd runs/<run_id>/generated_tests
pytest . -v
```

Generated tests contain:
- One `def test_<persona>_bug_<N>_<title>()` function per bug with reproduction steps as comments
- One `def test_<persona>_obs_<N>_<description>()` function per high-severity observation (S3+)
- `page.get_by_role()` locators derived from the accessibility tree (resilient to layout changes)
- `expect()` assertions marked with `TODO` so you can fill in the actual assertion logic

## Running the smoke tests

```bash
pytest tests/ -v
```

The smoke test suite runs the full swarm pipeline against a local demo app with intentional bugs, using a mocked LLM. No API key is required.

## Architecture

```
swarm/
├── cli.py          # Typer CLI entrypoint
├── orchestrator.py # Spawns agents in parallel; manages browser lifecycle
├── agent.py        # Per-persona agent loop (tool calling state machine)
├── personas.py     # 6 built-in persona definitions
├── llm.py          # LiteLLM async chat wrapper
├── trace.py        # JSON-lines event recorder per agent
├── codegen.py      # Trace → pytest-playwright test file
├── report.py       # All traces → report.md
├── tools/
│   ├── browser.py  # Playwright tool wrappers
│   └── reporting.py# observe(), report_bug(), finish()
└── dashboard/
    ├── server.py   # FastAPI + WebSocket server
    └── static/     # Vanilla JS single-page dashboard
```
