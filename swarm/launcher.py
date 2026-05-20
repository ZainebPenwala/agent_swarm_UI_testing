"""Standalone launcher web-app for swarm-tester.

Served by `swarm ui` at http://127.0.0.1:8080.
Provides:
  GET  /                → form UI
  GET  /api/keys        → which keys are already configured
  POST /api/keys        → save an API key to .env
  POST /api/run         → spawn a swarm test, redirect to dashboard
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

load_dotenv()

app = FastAPI(title="Swarm Tester Launcher", docs_url=None, redoc_url=None)

_ENV_FILE = Path(".env")

# Track the most recently spawned swarm test subprocess so we can kill it
# before starting a new run (to free the dashboard port).
_active_proc: subprocess.Popen | None = None


# ── Helpers ───────────────────────────────────────────────────────────────────

def _read_env() -> dict[str, str]:
    pairs: dict[str, str] = {}
    if _ENV_FILE.exists():
        for line in _ENV_FILE.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                pairs[k.strip()] = v.strip()
    return pairs


def _write_key(key_name: str, value: str) -> None:
    """Write or update a single key in .env."""
    lines: list[str] = []
    found = False
    if _ENV_FILE.exists():
        for line in _ENV_FILE.read_text().splitlines():
            stripped = line.strip()
            if stripped.startswith(f"#{key_name}=") or stripped.startswith(f"# {key_name}="):
                # Was commented out — replace with active line
                lines.append(f"{key_name}={value}")
                found = True
            elif re.match(rf"^{re.escape(key_name)}\s*=", stripped):
                lines.append(f"{key_name}={value}")
                found = True
            else:
                lines.append(line)
    if not found:
        lines.append(f"{key_name}={value}")
    _ENV_FILE.write_text("\n".join(lines) + "\n")


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def index():
    return HTMLResponse(_HTML)


@app.get("/api/keys")
async def get_keys():
    env = _read_env()
    return JSONResponse({
        "anthropic": bool(env.get("ANTHROPIC_API_KEY", "").strip()),
        "openai":    bool(env.get("OPENAI_API_KEY", "").strip()),
    })


@app.post("/api/keys")
async def save_key(request: Request):
    body = await request.json()
    provider = body.get("provider", "")
    key_value = body.get("key", "").strip()
    if not key_value:
        return JSONResponse({"error": "Key value is empty"}, status_code=400)
    mapping = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}
    env_var = mapping.get(provider)
    if not env_var:
        return JSONResponse({"error": f"Unknown provider: {provider}"}, status_code=400)
    _write_key(env_var, key_value)
    os.environ[env_var] = key_value
    return JSONResponse({"saved": True, "var": env_var})


@app.post("/api/run")
async def start_run(request: Request):
    body = await request.json()
    url         = body.get("url", "").strip()
    steps       = min(int(body.get("steps", 25)), 30)
    model       = body.get("model", "gpt-4o").strip()
    port        = int(body.get("dashboard_port", 8000))
    concurrency = max(1, min(int(body.get("concurrency", 3)), 6))

    if not url:
        return JSONResponse({"error": "URL is required"}, status_code=400)

    global _active_proc

    # Kill the previous swarm test process if one is running.
    # This frees the dashboard port so the new test can start its own live dashboard.
    if _active_proc is not None and _active_proc.poll() is None:
        try:
            _active_proc.terminate()
            _active_proc.wait(timeout=5)
        except Exception:
            try:
                _active_proc.kill()
            except Exception:
                pass
    _active_proc = None

    # Also free the port forcefully in case something else grabbed it
    try:
        subprocess.run(["fuser", "-k", f"{port}/tcp"], capture_output=True, timeout=3)
        import asyncio as _asyncio
        await _asyncio.sleep(0.5)
    except Exception:
        pass

    env = os.environ.copy()
    env["SWARM_MAX_CONCURRENCY"] = str(concurrency)
    # Suppress Pydantic/UserWarnings from litellm in the subprocess
    env["PYTHONWARNINGS"] = "ignore::UserWarning"

    cmd = [
        sys.executable, "-m", "swarm.cli_entry",
        "test", url,
        "--steps", str(steps),
        "--model", model,
        "--port", str(port),
    ]

    # Redirect subprocess output to a log file so the launcher terminal stays clean.
    runs_dir = Path("runs")
    runs_dir.mkdir(exist_ok=True)
    log_file = runs_dir / f"run_{port}.log"
    log_fh = open(log_file, "w")

    _active_proc = subprocess.Popen(
        cmd,
        cwd=str(Path(".").resolve()),
        env=env,
        stdout=log_fh,
        stderr=log_fh,
    )
    return JSONResponse({
        "started": True,
        "dashboard": f"http://127.0.0.1:{port}",
        "log": str(log_file),
    })


@app.post("/api/demo")
async def start_demo_app(request: Request):
    """Start the built-in ShopEasy demo app on port 8001."""
    import importlib.util
    demo_path = Path(__file__).parent.parent / "tests" / "demo_app.py"
    if not demo_path.exists():
        return JSONResponse({"error": "Demo app not found"}, status_code=404)
    cmd = [
        sys.executable, "-m", "uvicorn",
        "tests.demo_app:app",
        "--port", "8001",
        "--host", "127.0.0.1",
    ]
    subprocess.Popen(
        cmd,
        cwd=str(Path(".").resolve()),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    import asyncio
    await asyncio.sleep(1.5)  # give it a moment to start
    return JSONResponse({"started": True, "url": "http://127.0.0.1:8001"})


# ── Embedded single-page HTML ─────────────────────────────────────────────────

_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1"/>
  <title>Swarm Tester</title>
  <link rel="preconnect" href="https://fonts.googleapis.com"/>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet"/>
  <style>
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }

    :root {
      --bg:       #08090d;
      --surface:  #111218;
      --surface2: #18191f;
      --border:   #1e2028;
      --border2:  #2a2c38;
      --accent:   #6366f1;
      --accent-h: #4f52d4;
      --text:     #f0f1f5;
      --muted:    #6b7280;
      --muted2:   #9ca3af;
      --green:    #22c55e;
      --red:      #ef4444;
      --yellow:   #f59e0b;
      --radius:   14px;
      --radius-sm: 9px;
    }

    body {
      background: var(--bg);
      color: var(--text);
      font-family: 'Inter', system-ui, -apple-system, sans-serif;
      font-size: 14px;
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
    }

    /* ── Hero ── */
    .hero {
      padding: 56px 20px 32px;
      text-align: center;
      width: 100%;
    }
    .hero-eyebrow {
      display: inline-flex; align-items: center; gap: 6px;
      background: rgba(99,102,241,.12); border: 1px solid rgba(99,102,241,.25);
      color: #a5b4fc; font-size: 11px; font-weight: 600; letter-spacing: .06em;
      text-transform: uppercase; padding: 5px 12px; border-radius: 20px;
      margin-bottom: 18px;
    }
    .hero-title {
      font-size: clamp(26px, 5vw, 40px);
      font-weight: 800;
      letter-spacing: -1px;
      line-height: 1.15;
      margin-bottom: 10px;
    }
    .hero-title span {
      background: linear-gradient(135deg, #6366f1, #a78bfa, #38bdf8);
      -webkit-background-clip: text;
      -webkit-text-fill-color: transparent;
      background-clip: text;
    }
    .hero-sub {
      color: var(--muted2);
      font-size: 15px;
      line-height: 1.6;
      max-width: 440px;
      margin: 0 auto;
    }

    /* ── Card ── */
    .card {
      width: 100%;
      max-width: 480px;
      background: var(--surface);
      border: 1px solid var(--border2);
      border-radius: var(--radius);
      padding: 32px;
      margin: 0 20px 40px;
    }

    /* ── Fields ── */
    .field { margin-bottom: 20px; }

    .field-header {
      display: flex; align-items: center; justify-content: space-between;
      margin-bottom: 8px;
    }
    .field label {
      font-size: 12px; font-weight: 600;
      color: var(--muted2); letter-spacing: .03em;
    }
    .key-badge {
      display: inline-flex; align-items: center; gap: 4px;
      font-size: 11px; font-weight: 600;
      padding: 2px 8px; border-radius: 20px;
      transition: all .2s;
    }
    .key-badge.ok  { background: rgba(34,197,94,.12); color: #4ade80; border: 1px solid rgba(34,197,94,.2); }
    .key-badge.err { background: rgba(239,68,68,.10); color: #f87171; border: 1px solid rgba(239,68,68,.2); }

    /* Inputs */
    .input-wrap { position: relative; display: flex; align-items: center; }
    input[type=text], input[type=url], input[type=password], select, textarea {
      width: 100%;
      background: var(--surface2);
      border: 1px solid var(--border2);
      border-radius: var(--radius-sm);
      color: var(--text);
      font-family: inherit;
      font-size: 14px;
      padding: 11px 14px;
      outline: none;
      transition: border-color .15s, box-shadow .15s;
      -webkit-appearance: none;
    }
    input:focus, select:focus {
      border-color: var(--accent);
      box-shadow: 0 0 0 3px rgba(99,102,241,.15);
    }
    input::placeholder { color: var(--muted); }
    select { cursor: pointer; }
    select option { background: var(--surface2); }

    /* URL row */
    .url-wrap { display: flex; gap: 8px; }
    .url-wrap input { flex: 1; }
    .btn-demo {
      display: inline-flex; align-items: center; gap: 5px;
      padding: 0 14px; height: 42px; border-radius: var(--radius-sm);
      background: var(--surface2); border: 1px solid var(--border2);
      color: var(--muted2); font-size: 12px; font-weight: 600;
      cursor: pointer; white-space: nowrap; transition: all .15s;
      flex-shrink: 0;
    }
    .btn-demo:hover { border-color: var(--yellow); color: var(--yellow); }

    .field-note {
      font-size: 11px; color: var(--muted); margin-top: 6px; line-height: 1.5;
    }
    .field-note.ok  { color: #4ade80; }
    .field-note.err { color: #f87171; }
    .field-note.warn { color: var(--yellow); }

    /* API key row */
    .key-row { display: flex; gap: 8px; }
    .key-row input { flex: 1; }
    .btn-save {
      padding: 0 16px; height: 42px; border-radius: var(--radius-sm);
      background: transparent; border: 1px solid var(--border2);
      color: var(--muted2); font-size: 13px; font-weight: 600;
      cursor: pointer; white-space: nowrap; transition: all .15s; flex-shrink: 0;
    }
    .btn-save:hover { border-color: var(--accent); color: var(--accent); }

    /* Advanced toggle */
    .adv-toggle {
      display: flex; align-items: center; gap: 8px;
      background: none; border: none; color: var(--muted); font-size: 12px;
      font-weight: 600; cursor: pointer; padding: 0; margin-bottom: 0;
      transition: color .15s; font-family: inherit;
    }
    .adv-toggle:hover { color: var(--muted2); }
    .adv-arrow { transition: transform .2s; display: inline-block; font-size: 10px; }
    .adv-arrow.open { transform: rotate(90deg); }

    .adv-body {
      display: none; padding-top: 18px;
    }
    .adv-body.open { display: block; }

    /* Sliders */
    .slider-field { margin-bottom: 18px; }
    .slider-header { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 8px; }
    .slider-label { font-size: 12px; font-weight: 600; color: var(--muted2); }
    .slider-val { font-size: 15px; font-weight: 700; color: var(--accent); }
    .slider-hint { font-size: 11px; color: var(--muted); margin-top: 4px; }
    input[type=range] {
      width: 100%; accent-color: var(--accent); cursor: pointer;
      height: 4px; padding: 0;
    }

    /* Divider */
    .divider { border: none; border-top: 1px solid var(--border); margin: 22px 0; }

    /* Start button */
    .btn-start {
      display: flex; align-items: center; justify-content: center; gap: 10px;
      width: 100%; padding: 14px; border-radius: var(--radius-sm);
      background: linear-gradient(135deg, #6366f1, #4f46e5);
      color: #fff; font-size: 15px; font-weight: 700;
      border: none; cursor: pointer;
      box-shadow: 0 4px 20px rgba(99,102,241,.35);
      transition: opacity .15s, transform .1s, box-shadow .15s;
      font-family: inherit;
    }
    .btn-start:hover { opacity: .92; box-shadow: 0 6px 28px rgba(99,102,241,.45); }
    .btn-start:active { transform: scale(.99); }
    .btn-start:disabled { opacity: .45; cursor: not-allowed; transform: none; }
    .btn-start svg { width: 18px; height: 18px; flex-shrink: 0; }

    /* ── Agent chips ── */
    .agents-row {
      display: flex; flex-wrap: wrap; justify-content: center; gap: 8px;
      max-width: 520px; margin: 0 20px 48px; width: calc(100% - 40px);
    }
    .agent-chip {
      display: flex; align-items: center; gap: 6px;
      background: var(--surface); border: 1px solid var(--border2);
      border-radius: 20px; padding: 5px 12px 5px 8px;
      font-size: 12px; color: var(--muted2);
    }
    .agent-chip span { font-size: 14px; }

    /* ── Overlay ── */
    #launch-overlay {
      display: none; position: fixed; inset: 0;
      background: rgba(0,0,0,.75); backdrop-filter: blur(4px);
      align-items: center; justify-content: center; z-index: 100;
    }
    #launch-overlay.show { display: flex; }
    .launch-box {
      background: var(--surface); border: 1px solid var(--border2);
      border-radius: var(--radius); padding: 44px 40px;
      text-align: center; max-width: 400px; width: 90%;
      box-shadow: 0 24px 80px rgba(0,0,0,.6);
    }
    .launch-icon { font-size: 40px; margin-bottom: 16px; }
    .launch-box h3 { font-size: 22px; font-weight: 800; margin-bottom: 8px; }
    .launch-box p  { color: var(--muted2); font-size: 13px; line-height: 1.7; }
    .countdown {
      font-size: 48px; font-weight: 800;
      background: linear-gradient(135deg, #6366f1, #a78bfa);
      -webkit-background-clip: text; -webkit-text-fill-color: transparent;
      background-clip: text;
      margin: 16px 0;
    }
    .btn-open {
      display: inline-flex; align-items: center; gap: 8px;
      margin-top: 18px; padding: 12px 24px; border-radius: var(--radius-sm);
      background: linear-gradient(135deg, #6366f1, #4f46e5);
      color: #fff; font-size: 14px; font-weight: 700;
      text-decoration: none; transition: opacity .15s;
    }
    .btn-open:hover { opacity: .88; }

    /* ── Toast ── */
    #toast {
      position: fixed; bottom: 28px; left: 50%; transform: translateX(-50%);
      background: var(--surface2); border: 1px solid var(--border2);
      border-radius: 10px; padding: 10px 20px;
      font-size: 13px; color: var(--text);
      opacity: 0; transition: opacity .2s; pointer-events: none;
      white-space: nowrap; z-index: 200;
    }
    #toast.show { opacity: 1; }

    @media (max-width: 520px) {
      .card { padding: 24px 20px; }
      .hero { padding: 40px 20px 24px; }
    }
  </style>
</head>
<body>

<!-- Hero -->
<div class="hero">
  <div class="hero-eyebrow">⚡ AI-Powered · 6 Agents · Parallel</div>
  <h1 class="hero-title">Swarm <span>UI Testing</span></h1>
  <p class="hero-sub">Paste a URL. Six AI testers explore your site, find bugs, and write the report — automatically.</p>
</div>

<!-- Form card -->
<div class="card">

  <!-- URL -->
  <div class="field">
    <div class="field-header">
      <label for="url">Website URL</label>
    </div>
    <div class="url-wrap">
      <input type="url" id="url" placeholder="https://your-site.com" autocomplete="off" spellcheck="false"/>
      <button class="btn-demo" onclick="loadDemoUrl()">🛍 Demo</button>
    </div>
    <div class="field-note" id="demo-hint"></div>
  </div>

  <!-- Model -->
  <div class="field">
    <div class="field-header">
      <label for="model">AI Model</label>
    </div>
    <select id="model" onchange="onModelChange()">
      <optgroup label="OpenAI">
        <option value="gpt-4o" selected>GPT-4o — Recommended</option>
        <option value="gpt-4o-mini">GPT-4o Mini — Faster &amp; cheaper</option>
        <option value="gpt-5-mini">GPT-5 Mini</option>
      </optgroup>
      <optgroup label="Anthropic">
        <option value="claude-sonnet-4-5">Claude Sonnet 4.5</option>
      </optgroup>
    </select>
  </div>

  <!-- API Key -->
  <div class="field">
    <div class="field-header">
      <label id="key-label">OpenAI API Key</label>
      <span class="key-badge" id="key-badge"></span>
    </div>
    <div class="key-row">
      <input type="password" id="api-key" placeholder="sk-proj-…" autocomplete="off"/>
      <button class="btn-save" onclick="saveKey()">Save</button>
    </div>
  </div>

  <!-- Advanced (collapsed) -->
  <div class="field" style="margin-bottom:22px;">
    <button class="adv-toggle" onclick="toggleAdv()">
      <span class="adv-arrow" id="adv-arrow">▶</span>
      Advanced settings
    </button>
    <div class="adv-body" id="adv-body">

      <div class="slider-field">
        <div class="slider-header">
          <span class="slider-label">Steps per agent</span>
          <span class="slider-val" id="steps-val">25</span>
        </div>
        <input type="range" id="steps" min="5" max="30" value="25"
               oninput="document.getElementById('steps-val').textContent=this.value"/>
        <div class="slider-hint">More steps → deeper exploration. 25 is a good balance.</div>
      </div>

      <div class="slider-field" style="margin-bottom:0;">
        <div class="slider-header">
          <span class="slider-label">Concurrent agents</span>
          <span class="slider-val" id="conc-val">3</span>
        </div>
        <input type="range" id="concurrency" min="1" max="6" value="3"
               oninput="document.getElementById('conc-val').textContent=this.value"/>
        <div class="slider-hint">Lower = fewer API rate-limit errors. 3 is safe.</div>
      </div>

    </div>
  </div>

  <!-- Start -->
  <button class="btn-start" id="start-btn" onclick="startRun()">
    <svg viewBox="0 0 20 20" fill="currentColor"><path d="M6.3 2.84A1.5 1.5 0 004 4.11v11.78a1.5 1.5 0 002.3 1.27l9.344-5.891a1.5 1.5 0 000-2.538L6.3 2.841z"/></svg>
    Start Testing
  </button>

</div>

<!-- Agent chips -->
<div class="agents-row">
  <div class="agent-chip"><span>🔍</span> Curious Explorer</div>
  <div class="agent-chip"><span>⚡</span> Impatient Speedrunner</div>
  <div class="agent-chip"><span>😕</span> Confused First-Timer</div>
  <div class="agent-chip"><span>🔐</span> Edge-Case Tester</div>
  <div class="agent-chip"><span>📱</span> Mobile User</div>
  <div class="agent-chip"><span>♿</span> Accessibility Auditor</div>
</div>

<!-- Launch overlay -->
<div id="launch-overlay">
  <div class="launch-box">
    <div class="launch-icon">🚀</div>
    <h3>Agents are live!</h3>
    <p>6 AI testers are browsing your site right now.<br>Dashboard opens in</p>
    <div class="countdown" id="countdown">5</div>
    <p style="font-size:12px;color:var(--muted);">or jump there now</p>
    <a id="dash-link" href="#" class="btn-open">Open Live Dashboard →</a>
  </div>
</div>

<div id="toast"></div>

<script>
const MODEL_PROVIDER = {
  'claude-sonnet-4-5': 'anthropic',
  'gpt-4o':            'openai',
  'gpt-4o-mini':       'openai',
  'gpt-5-mini':        'openai',
};

let dashUrl = 'http://127.0.0.1:8000';

fetch('/api/keys').then(r => r.json()).then(() => onModelChange());

function onModelChange() {
  const model    = document.getElementById('model').value;
  const provider = MODEL_PROVIDER[model] || 'openai';
  const isAnthro = provider === 'anthropic';
  document.getElementById('key-label').textContent  = isAnthro ? 'Anthropic API Key' : 'OpenAI API Key';
  document.getElementById('api-key').placeholder    = isAnthro ? 'sk-ant-…' : 'sk-proj-…';

  fetch('/api/keys').then(r => r.json()).then(data => {
    const badge = document.getElementById('key-badge');
    if (data[provider]) {
      badge.textContent = '✓ Saved';
      badge.className   = 'key-badge ok';
    } else {
      badge.textContent = 'Not saved';
      badge.className   = 'key-badge err';
    }
  });
}

function saveKey() {
  const model    = document.getElementById('model').value;
  const provider = MODEL_PROVIDER[model] || 'openai';
  const key      = document.getElementById('api-key').value.trim();
  if (!key) { showToast('Paste your API key first.'); return; }

  fetch('/api/keys', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ provider, key }),
  }).then(r => r.json()).then(d => {
    if (d.saved) { document.getElementById('api-key').value = ''; onModelChange(); showToast('API key saved ✓'); }
    else showToast('Error: ' + (d.error || 'unknown'));
  });
}

function toggleAdv() {
  const body  = document.getElementById('adv-body');
  const arrow = document.getElementById('adv-arrow');
  const open  = body.classList.toggle('open');
  arrow.classList.toggle('open', open);
}

function loadDemoUrl() {
  const hint = document.getElementById('demo-hint');
  hint.textContent = 'Starting demo site…';
  hint.className   = 'field-note warn';

  fetch('/api/demo', { method: 'POST' })
    .then(r => r.json())
    .then(d => {
      if (d.started) {
        document.getElementById('url').value = d.url;
        hint.textContent = '✓ Demo running at ' + d.url;
        hint.className   = 'field-note ok';
      } else {
        hint.textContent = d.error || 'Could not start demo.';
        hint.className   = 'field-note err';
      }
    })
    .catch(() => {
      document.getElementById('url').value = 'http://127.0.0.1:8001';
      hint.textContent = 'Demo URL loaded.';
      hint.className   = 'field-note';
    });
}

function startRun() {
  const url         = document.getElementById('url').value.trim();
  const steps       = parseInt(document.getElementById('steps').value);
  const concurrency = parseInt(document.getElementById('concurrency').value);
  const model       = document.getElementById('model').value;

  if (!url || !url.startsWith('http')) {
    showToast('Enter a valid URL starting with http:// or https://');
    return;
  }

  const btn = document.getElementById('start-btn');
  btn.innerHTML = '<svg viewBox="0 0 20 20" fill="currentColor" style="width:18px;height:18px;animation:spin 1s linear infinite"><path d="M10 3a7 7 0 100 14A7 7 0 0010 3zm0 2a5 5 0 110 10A5 5 0 0110 5z" opacity=".3"/><path d="M10 3a7 7 0 017 7h-2a5 5 0 00-5-5V3z"/></svg> Starting…';
  btn.disabled = true;

  fetch('/api/run', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ url, steps, concurrency, model }),
  }).then(r => r.json()).then(d => {
    if (d.error) {
      showToast('Error: ' + d.error);
      resetBtn();
      return;
    }
    dashUrl = d.dashboard || 'http://127.0.0.1:8000';
    document.getElementById('dash-link').href = dashUrl;
    document.getElementById('launch-overlay').classList.add('show');

    let secs = 5;
    const t = setInterval(() => {
      secs--;
      document.getElementById('countdown').textContent = secs;
      if (secs <= 0) { clearInterval(t); window.location.href = dashUrl; }
    }, 1000);
  }).catch(() => {
    showToast('Could not start. Is your API key saved?');
    resetBtn();
  });
}

function resetBtn() {
  const btn = document.getElementById('start-btn');
  btn.innerHTML = '<svg viewBox="0 0 20 20" fill="currentColor" style="width:18px;height:18px"><path d="M6.3 2.84A1.5 1.5 0 004 4.11v11.78a1.5 1.5 0 002.3 1.27l9.344-5.891a1.5 1.5 0 000-2.538L6.3 2.841z"/></svg> Start Testing';
  btn.disabled = false;
}

function showToast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.add('show');
  setTimeout(() => el.classList.remove('show'), 3500);
}

// Spin animation for loading state
const style = document.createElement('style');
style.textContent = '@keyframes spin { to { transform: rotate(360deg); } }';
document.head.appendChild(style);
</script>
</body>
</html>
"""
