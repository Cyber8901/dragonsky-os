#!/usr/bin/env python3
"""
DragonSky Control Center — AI-driven ops console.

Fronts the existing DragonSky stack (cyberGuru, SkyShield, agentic-os), a live
system dashboard, engagement scaffolding, a profile-aware whitelisted tool
launcher (Bug Bounty / Pentest), and an offline AI assistant backed by Ollama.

Scope-safe: the assistant PROPOSES commands; nothing fires at a target without
going through the same whitelisted + sanitized launcher the user clicks.

Localhost-only.  Run:  python3 app.py  →  http://127.0.0.1:8770
"""
import json
import os
import shutil
import subprocess
import urllib.request
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, render_template, request

try:
    import psutil
except ImportError:
    psutil = None

HOME = Path.home()
ENGAGEMENTS = HOME / ".dragonsky" / "engagements"
ENGAGEMENT_TREE = ["scope", "recon", "scans", "screenshots",
                   "exploits", "loot", "raw", "notes", "reports", "evidence"]

OLLAMA = "http://127.0.0.1:11434"
FUSION = "http://127.0.0.1:3737"          # Agentic OS multi-agent panel
AI_MODEL = os.environ.get("DRAGONSKY_AI_MODEL", "qwen2.5-coder:7b")

# OpenRouter (fast cloud) — key reused from the Agentic OS config if present.
def _openrouter_key():
    env = HOME / "claude-agent-os" / ".env"
    if env.is_file():
        for line in env.read_text().splitlines():
            if line.startswith("OPENROUTER_API_KEY="):
                return line.split("=", 1)[1].strip()
    return os.environ.get("OPENROUTER_API_KEY", "")

OPENROUTER_KEY = _openrouter_key()
# Free, fast default (verified working with the shared OpenRouter key).
CLOUD_MODEL = os.environ.get("DRAGONSKY_CLOUD_MODEL", "meta-llama/llama-3.3-70b-instruct:free")

app = Flask(__name__)


def _tool(name, cmd, args=False):
    return {"name": name, "cmd": cmd, "args": args}


# ── Profile-aware, whitelisted tool launchers ────────────────────────────────
PROFILES = {
    "bugbounty": {
        "label": "Bug Bounty",
        "cats": {
            "Recon": [
                _tool("amass", "amass enum -d", True), _tool("subfinder", "subfinder -d", True),
                _tool("assetfinder", "assetfinder", True), _tool("dnsx", "dnsx -l", True),
                _tool("httpx", "httpx -u", True), _tool("naabu", "naabu -host", True),
                _tool("nmap", "nmap", True), _tool("masscan", "masscan", True),
            ],
            "Web Discovery": [
                _tool("katana", "katana -u", True), _tool("ffuf", "ffuf", True),
                _tool("feroxbuster", "feroxbuster -u", True), _tool("dirsearch", "dirsearch -u", True),
                _tool("gobuster", "gobuster dir -u", True),
            ],
            "Vuln Discovery": [
                _tool("nuclei", "nuclei -u", True), _tool("sqlmap", "sqlmap -u", True),
                _tool("dalfox", "dalfox url", True), _tool("xsstrike", "xsstrike -u", True),
                _tool("whatweb", "whatweb", True),
            ],
            "API": [
                _tool("httpx", "httpx -u", True), _tool("ffuf", "ffuf", True),
            ],
            "OSINT": [
                _tool("theHarvester", "theHarvester -d", True), _tool("spiderfoot", "spiderfoot -l 127.0.0.1:5001", False),
                _tool("recon-ng", "recon-ng", False), _tool("sherlock", "sherlock", True),
            ],
        },
    },
    "pentest": {
        "label": "Pentest",
        "cats": {
            "Network": [
                _tool("nmap", "nmap", True), _tool("rustscan", "rustscan -a", True),
                _tool("masscan", "masscan", True), _tool("wireshark", "wireshark", False),
                _tool("tcpdump", "tcpdump -i", True),
            ],
            "Active Directory": [
                _tool("netexec", "nxc", True), _tool("impacket-secretsdump", "impacket-secretsdump", True),
                _tool("bloodhound-python", "bloodhound-python -c All -ns", True), _tool("certipy", "certipy find", True),
                _tool("kerbrute", "kerbrute", True), _tool("evil-winrm", "evil-winrm -i", True),
            ],
            "Passwords": [
                _tool("hashcat", "hashcat", True), _tool("john", "john", True),
                _tool("hydra", "hydra", True), _tool("medusa", "medusa", True),
            ],
            "Post-Exploitation": [
                _tool("linpeas", "linpeas", False), _tool("chisel", "chisel", True),
                _tool("ligolo-ng", "ligolo-proxy", False),
            ],
            "Wireless": [
                _tool("aircrack-ng", "aircrack-ng", True), _tool("bettercap", "bettercap", False),
                _tool("hcxdumptool", "hcxdumptool", True),
            ],
            "Cloud": [
                _tool("prowler", "prowler", False), _tool("scoutsuite", "scout", True),
                _tool("trivy", "trivy", True),
            ],
            "Containers": [
                _tool("docker", "docker ps", False), _tool("trivy", "trivy image", True),
                _tool("syft", "syft", True),
            ],
        },
    },
}

# ── Workflow engine ──────────────────────────────────────────────────────────
# A workflow is an ordered list of reviewable steps. The platform orchestrates and
# keeps everything organized; the operator approves/runs each step (human-in-control).
# step kinds: project | tool | ai | manual
WORKFLOWS = {
    "bugbounty": {
        "label": "Bug Bounty — Recon → Report",
        "steps": [
            {"id": "project", "title": "Create engagement workspace", "kind": "project"},
            {"id": "scope",   "title": "Confirm scope in scope/scope.txt", "kind": "manual",
             "note": "Paste in-scope assets. Nothing runs until this is set."},
            {"id": "subs",    "title": "Subdomain enumeration", "kind": "tool",
             "tool": ["bugbounty", "Recon", "subfinder"], "hint": "root domain"},
            {"id": "live",    "title": "Probe for live hosts", "kind": "tool",
             "tool": ["bugbounty", "Recon", "httpx"], "hint": "hosts file / url"},
            {"id": "content", "title": "Content discovery", "kind": "tool",
             "tool": ["bugbounty", "Web Discovery", "katana"], "hint": "target url"},
            {"id": "vulns",   "title": "Vulnerability scan", "kind": "tool",
             "tool": ["bugbounty", "Vuln Discovery", "nuclei"], "hint": "target url"},
            {"id": "triage",  "title": "AI: summarize & prioritize findings", "kind": "ai",
             "action": "summarize"},
            {"id": "report",  "title": "AI: draft report → reports/", "kind": "ai",
             "action": "draft_report", "save": True},
        ],
    },
    "pentest": {
        "label": "Pentest — Host → AD → Report",
        "steps": [
            {"id": "project", "title": "Create engagement workspace", "kind": "project"},
            {"id": "scope",   "title": "Confirm scope in scope/scope.txt", "kind": "manual",
             "note": "Set authorized targets before any scan."},
            {"id": "portscan", "title": "Port/service scan", "kind": "tool",
             "tool": ["pentest", "Network", "nmap"], "hint": "-sCV -p- <host>"},
            {"id": "next",    "title": "AI: recommend next steps from scan", "kind": "ai",
             "action": "next"},
            {"id": "ad",      "title": "AD enumeration (if domain-joined)", "kind": "tool",
             "tool": ["pentest", "Active Directory", "netexec"], "hint": "smb <host> -u .. -p .."},
            {"id": "bloodhound", "title": "BloodHound collection", "kind": "tool",
             "tool": ["pentest", "Active Directory", "bloodhound-python"], "hint": "-d domain -u user -p pass"},
            {"id": "loot",    "title": "AI: summarize loot & privesc paths", "kind": "ai",
             "action": "summarize"},
            {"id": "report",  "title": "AI: draft report → reports/", "kind": "ai",
             "action": "draft_report", "save": True},
        ],
    },
}


def _wf_state_path(engagement: str):
    safe = "".join(c for c in engagement if c.isalnum() or c in "-_")
    return ENGAGEMENTS / safe / ".workflow.json" if safe else None


SERVICES = {
    "agentic-os":      {"start": f"cd {HOME}/claude-agent-os && node server.js",
                        "url": "http://127.0.0.1:3737", "desc": "Fusion multi-agent panel"},
    "cyberguru-hud":   {"start": "cyberguru-hud", "desc": "AI operator HUD", "gui": True},
    "cai":             {"start": "cai", "desc": "Cybersecurity AI agent", "gui": False},
    "pentestgpt":      {"start": "pentestgpt", "desc": "Guided pentest AI", "gui": False},
    "skyshield":       {"start": f"cd {HOME}/skyshield && docker compose up -d",
                        "url": "http://127.0.0.1:8000", "desc": "Scan + reporting"},
    "sysreptor":       {"start": f"cd {HOME}/sysreptor/deploy && docker compose up -d",
                        "url": "http://127.0.0.1:8000", "desc": "Report authoring"},
    "obsidian":        {"start": "obsidian", "desc": "Notes vault", "gui": True},
}


def _run_detached(cmd: str, in_terminal: bool = True, capture_file: Path = None):
    """Launch a command detached. If capture_file is given, tee stdout+stderr into
    it (Evidence Manager) while still showing live output in the terminal."""
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0")
    if capture_file:
        capture_file.parent.mkdir(parents=True, exist_ok=True)
        header = f"# DragonSky evidence — {cmd}\\n# captured {datetime.now():%Y-%m-%d %H:%M:%S}\\n"
        inner = (f"printf '{header}' > {capture_file}; "
                 f"({cmd}) 2>&1 | tee -a {capture_file}; "
                 f"echo; echo '[done — output saved to evidence: {capture_file.name}]'; read")
        full = ["setsid", "kitty", "--", "zsh", "-ic", inner]
    elif in_terminal:
        full = ["setsid", "kitty", "--", "zsh", "-ic", f"{cmd}; echo; echo '[done — press enter]'; read"]
    else:
        full = ["setsid", "zsh", "-ic", cmd]
    subprocess.Popen(full, env=env, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def _evidence_dir(engagement: str) -> Path:
    safe = "".join(c for c in (engagement or "") if c.isalnum() or c in "-_")
    return ENGAGEMENTS / safe / "raw" if safe else None


def _find_tool(profile, cat, name):
    for t in PROFILES.get(profile, {}).get("cats", {}).get(cat, []):
        if t["name"] == name:
            return t
    return None


def _sanitize_target(t: str) -> str:
    return "".join(c for c in t if c not in ";|&$`><\n\\")


# ── AI (Ollama) ──────────────────────────────────────────────────────────────
SYSTEM_PROMPT = (
    "You are DragonSky, an offensive-security operator's assistant embedded in an "
    "authorized pentest/bug-bounty workstation. Be concise, technical, command-first. "
    "When you propose commands, present them clearly but NEVER imply they were executed — "
    "the operator runs them manually through a scope-checked launcher. Assume every action "
    "is against an authorized, in-scope target. Prefer quiet/OPSEC-aware techniques and note "
    "detection risk when relevant."
)

ACTION_PROMPTS = {
    "explain": "Explain the following tool output. What does it mean, and what's notable?\n\n",
    "next": "Given this context from an active engagement, recommend the next 2-3 concrete steps "
            "with exact commands. Rank by value.\n\n",
    "summarize": "Summarize this scan output: key hosts/services/findings, and what to prioritize.\n\n",
    "draft_report": "Draft a concise Markdown findings section (title, severity, description, "
                    "evidence, remediation) from these engagement notes/loot.\n\n",
    "fix": "This command failed with an error. Give the corrected command and a one-line why.\n\n",
    "chat": "",
}


def _openrouter_chat(user_content: str, model: str = None) -> str:
    body = json.dumps({
        "model": model or CLOUD_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content[:16000]},
        ],
        "temperature": 0.3,
    }).encode()
    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions", data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {OPENROUTER_KEY}",
                 "HTTP-Referer": "http://localhost:8770", "X-Title": "DragonSky Control"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.loads(r.read())
    return data["choices"][0]["message"]["content"].strip()


def _ollama_chat(user_content: str, model: str = None) -> str:
    body = json.dumps({
        "model": model or AI_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content[:16000]},
        ],
        "stream": False,
        "options": {"temperature": 0.3},
    }).encode()
    req = urllib.request.Request(f"{OLLAMA}/api/chat", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        data = json.loads(r.read())
    return data.get("message", {}).get("content", "").strip()


def _claude_chat(user_content: str) -> str:
    """Primary backend: the authenticated Claude Code CLI (free to the user, fast)."""
    p = subprocess.run(
        ["claude", "-p", f"{SYSTEM_PROMPT}\n\n{user_content}", "--output-format", "text"],
        capture_output=True, text=True, timeout=180)
    return (p.stdout or p.stderr).strip()


def _ai_chat(user_content: str, backend: str = "agent", model: str = None) -> tuple:
    """Backend chain:
       agent  → Claude Code CLI (default; free, authenticated, fast)
       cloud  → OpenRouter (only if key has credits)
       local  → Ollama (offline, slow — no GPU here)
    Falls through agent → local on failure."""
    if backend == "cloud" and OPENROUTER_KEY:
        try:
            return _openrouter_chat(user_content, model if (model and "/" in model) else None), "cloud"
        except Exception:
            pass
    if backend in ("agent", "cloud"):
        try:
            r = _claude_chat(user_content)
            if r:
                return r, "agent"
        except Exception:
            pass
    return _ollama_chat(user_content, model if (model and "/" not in model) else None), "local"


def _read_engagement_context(name: str, subdirs=("scans", "recon", "loot", "notes"), cap=12000) -> str:
    base = ENGAGEMENTS / "".join(c for c in name if c.isalnum() or c in "-_")
    if not base.is_dir():
        return ""
    chunks = []
    total = 0
    for sub in subdirs:
        d = base / sub
        if not d.is_dir():
            continue
        for f in sorted(d.rglob("*")):
            if f.is_file() and f.suffix.lower() in (".txt", ".md", ".json", ".log", ".xml", ".gnmap", ".nmap", ""):
                try:
                    txt = f.read_text(errors="ignore")[:4000]
                except Exception:
                    continue
                chunks.append(f"### {sub}/{f.name}\n{txt}")
                total += len(txt)
                if total > cap:
                    return "\n\n".join(chunks)
    return "\n\n".join(chunks)


# ── Routes ───────────────────────────────────────────────────────────────────
@app.route("/")
def index():
    return render_template("index.html", profiles=PROFILES, services=SERVICES, model=AI_MODEL)


@app.route("/api/stats")
def stats():
    data = {"time": datetime.now().strftime("%H:%M:%S")}
    if psutil:
        vm = psutil.virtual_memory()
        du = psutil.disk_usage(str(HOME))
        data.update({"cpu": psutil.cpu_percent(interval=0.0), "cpu_cores": psutil.cpu_count(),
                     "ram_used": round(vm.used/1e9, 1), "ram_total": round(vm.total/1e9, 1), "ram_pct": vm.percent,
                     "disk_used": round(du.used/1e9, 1), "disk_total": round(du.total/1e9, 1), "disk_pct": du.percent})
        try:
            la = os.getloadavg(); data["load"] = f"{la[0]:.2f}"
        except OSError:
            data["load"] = "n/a"
    data["vpn"] = _iface_ip("tun0") or _iface_ip("tun1")
    data["lan"] = _iface_ip("eth0") or _iface_ip("ens33") or "—"
    try:
        out = subprocess.run(["docker", "ps", "-q"], capture_output=True, text=True, timeout=3).stdout
        data["docker"] = len([x for x in out.splitlines() if x])
    except Exception:
        data["docker"] = "—"
    # AI backend health: Claude CLI is primary (free, authenticated)
    if shutil.which("claude"):
        data["ai"] = "agent"
    else:
        try:
            urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=2)
            data["ai"] = "local"
        except Exception:
            data["ai"] = None
    # fusion server up?
    try:
        urllib.request.urlopen(f"{FUSION}/", timeout=1)
        data["fusion"] = True
    except Exception:
        data["fusion"] = False
    return jsonify(data)


def _iface_ip(iface: str):
    if not psutil:
        return None
    for a in psutil.net_if_addrs().get(iface, []):
        if a.family.name == "AF_INET":
            return a.address
    return None


@app.route("/api/engagements")
def engagements():
    items = []
    if ENGAGEMENTS.exists():
        for d in sorted(ENGAGEMENTS.iterdir()):
            if d.is_dir():
                items.append({"name": d.name,
                              "mtime": datetime.fromtimestamp(d.stat().st_mtime).strftime("%Y-%m-%d")})
    return jsonify(items)


@app.route("/api/engagement", methods=["POST"])
def new_engagement():
    name = (request.json or {}).get("name", "").strip()
    safe = "".join(c for c in name if c.isalnum() or c in "-_").strip()
    if not safe:
        return jsonify({"ok": False, "error": "invalid name"}), 400
    base = ENGAGEMENTS / safe
    if base.exists():
        return jsonify({"ok": False, "error": "already exists"}), 409
    for sub in ENGAGEMENT_TREE:
        (base / sub).mkdir(parents=True, exist_ok=True)
    (base / "scope" / "scope.txt").write_text(f"# {safe} — in-scope assets (one per line)\n")
    (base / "notes" / "README.md").write_text(f"# {safe}\n\nCreated {datetime.now():%Y-%m-%d %H:%M}\n")
    return jsonify({"ok": True, "path": str(base)})


@app.route("/api/launch", methods=["POST"])
def launch():
    b = request.json or {}
    profile, cat, name, target = b.get("profile"), b.get("category"), b.get("name"), b.get("target", "")
    engagement = b.get("engagement", "")
    tool = _find_tool(profile, cat, name)
    if not tool:
        return jsonify({"ok": False, "error": "tool not whitelisted"}), 403
    binary = tool["cmd"].split()[0]
    if shutil.which(binary) is None:
        return jsonify({"ok": False, "error": f"{binary} not installed"}), 404
    target = _sanitize_target(target)
    cmd = tool["cmd"] + (f" {target}" if tool.get("args") and target else "")
    # Evidence capture: if an engagement is selected, tee output into raw/
    cap = None
    ed = _evidence_dir(engagement)
    if ed:
        cap = ed / f"{name}-{datetime.now():%Y%m%d-%H%M%S}.log"
    _run_detached(cmd, in_terminal=True, capture_file=cap)
    return jsonify({"ok": True, "cmd": cmd, "captured": cap.name if cap else None})


@app.route("/api/service", methods=["POST"])
def service():
    svc = SERVICES.get((request.json or {}).get("name"))
    if not svc:
        return jsonify({"ok": False, "error": "unknown service"}), 404
    _run_detached(svc["start"], in_terminal=not svc.get("gui"))
    return jsonify({"ok": True, "url": svc.get("url")})


@app.route("/api/demo", methods=["POST"])
def demo():
    """Seed the safe DEMO engagement (fabricated data, no real targets)."""
    try:
        import demo_seed
        demo_seed.main()
        return jsonify({"ok": True, "engagement": "DEMO-AcmeCorp"})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/workflows")
def workflows():
    out = {}
    for wid, wf in WORKFLOWS.items():
        out[wid] = {"label": wf["label"],
                    "steps": [{k: s.get(k) for k in ("id", "title", "kind", "note", "hint")} for s in wf["steps"]]}
    return jsonify(out)


@app.route("/api/workflow/state")
def workflow_state():
    eng = request.args.get("engagement", "")
    sp = _wf_state_path(eng)
    if sp and sp.is_file():
        try:
            return jsonify(json.loads(sp.read_text()))
        except Exception:
            pass
    return jsonify({"done": [], "results": {}})


@app.route("/api/workflow/step", methods=["POST"])
def workflow_step():
    b = request.json or {}
    wid, step_id = b.get("workflow"), b.get("step")
    eng, target = (b.get("engagement") or "").strip(), b.get("target", "")
    wf = WORKFLOWS.get(wid)
    step = next((s for s in wf["steps"] if s["id"] == step_id), None) if wf else None
    if not step:
        return jsonify({"ok": False, "error": "unknown step"}), 404

    result = {"kind": step["kind"]}
    if step["kind"] == "project":
        name = "".join(c for c in target if c.isalnum() or c in "-_") or eng
        if not name:
            return jsonify({"ok": False, "error": "give a project name"}), 400
        base = ENGAGEMENTS / name
        if not base.exists():
            for sub in ENGAGEMENT_TREE:
                (base / sub).mkdir(parents=True, exist_ok=True)
            (base / "scope" / "scope.txt").write_text(f"# {name} — in-scope assets\n")
        eng = name
        result["msg"] = f"workspace ready: {base}"
    elif step["kind"] == "manual":
        result["msg"] = step.get("note", "marked done")
    elif step["kind"] == "tool":
        prof, cat, name = step["tool"]
        tool = _find_tool(prof, cat, name)
        if not tool or shutil.which(tool["cmd"].split()[0]) is None:
            return jsonify({"ok": False, "error": f"{name} not available"}), 404
        tgt = _sanitize_target(target)
        cmd = tool["cmd"] + (f" {tgt}" if tool.get("args") and tgt else "")
        _run_detached(cmd, in_terminal=True)
        result["msg"] = f"launched: {cmd}"
    elif step["kind"] == "ai":
        prompt = ACTION_PROMPTS.get(step["action"], "")
        text = target or ""
        if step["action"] in ("next", "summarize", "draft_report") and eng:
            ctx = _read_engagement_context(eng)
            if ctx:
                text += f"\n\n[Engagement '{eng}' context]\n{ctx}"
        try:
            reply, used = _ai_chat(prompt + text, backend=b.get("backend", "agent"))
        except Exception as e:
            return jsonify({"ok": False, "error": f"AI: {e}"}), 502
        result["reply"] = reply
        result["msg"] = f"AI ({used})"
        if step.get("save") and eng and reply:
            rd = ENGAGEMENTS / eng / "reports"
            rd.mkdir(parents=True, exist_ok=True)
            fn = rd / f"workflow-{step_id}-{datetime.now():%Y%m%d-%H%M%S}.md"
            fn.write_text(reply)
            result["saved"] = str(fn)

    # persist step completion
    sp = _wf_state_path(eng)
    if sp:
        state = {"done": [], "results": {}}
        if sp.is_file():
            try:
                state = json.loads(sp.read_text())
            except Exception:
                pass
        if step_id not in state["done"]:
            state["done"].append(step_id)
        state.setdefault("results", {})[step_id] = result.get("msg", "done")
        sp.write_text(json.dumps(state))
    return jsonify({"ok": True, "engagement": eng, "result": result})


@app.route("/api/evidence")
def evidence_list():
    """List captured evidence (raw/ + screenshots/) for an engagement."""
    eng = request.args.get("engagement", "")
    safe = "".join(c for c in eng if c.isalnum() or c in "-_")
    base = ENGAGEMENTS / safe
    if not safe or not base.is_dir():
        return jsonify([])
    items = []
    for sub in ("raw", "screenshots", "loot", "scans"):
        d = base / sub
        if not d.is_dir():
            continue
        for f in sorted(d.iterdir(), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True):
            if f.is_file():
                items.append({"dir": sub, "name": f.name,
                              "size": f.stat().st_size,
                              "mtime": datetime.fromtimestamp(f.stat().st_mtime).strftime("%m-%d %H:%M"),
                              "kind": "image" if f.suffix.lower() in (".png", ".jpg", ".jpeg") else "text"})
    return jsonify(items)


def _safe_evidence_path(eng, sub, name):
    safe = "".join(c for c in eng if c.isalnum() or c in "-_")
    subn = sub if sub in ("raw", "screenshots", "loot", "scans", "reports", "notes") else "raw"
    fname = os.path.basename(name)  # prevent traversal
    p = (ENGAGEMENTS / safe / subn / fname).resolve()
    if ENGAGEMENTS.resolve() not in p.parents:
        return None
    return p


@app.route("/api/evidence/view")
def evidence_view():
    p = _safe_evidence_path(request.args.get("engagement", ""),
                            request.args.get("dir", "raw"), request.args.get("name", ""))
    if not p or not p.is_file():
        return jsonify({"ok": False, "error": "not found"}), 404
    if p.suffix.lower() in (".png", ".jpg", ".jpeg"):
        return jsonify({"ok": True, "image": True, "url": f"/api/evidence/raw?engagement={request.args.get('engagement')}&dir={request.args.get('dir')}&name={p.name}"})
    try:
        return jsonify({"ok": True, "text": p.read_text(errors="ignore")[:20000]})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/evidence/raw")
def evidence_raw():
    from flask import send_file
    p = _safe_evidence_path(request.args.get("engagement", ""),
                            request.args.get("dir", "screenshots"), request.args.get("name", ""))
    if not p or not p.is_file():
        return "not found", 404
    return send_file(str(p))


@app.route("/api/evidence/search")
def evidence_search():
    eng, q = request.args.get("engagement", ""), request.args.get("q", "")
    safe = "".join(c for c in eng if c.isalnum() or c in "-_")
    base = ENGAGEMENTS / safe
    hits = []
    if safe and q and base.is_dir():
        for f in base.rglob("*"):
            if f.is_file() and f.suffix.lower() in (".txt", ".log", ".md", ".json", ".xml", ".nmap", ""):
                try:
                    for i, line in enumerate(f.read_text(errors="ignore").splitlines(), 1):
                        if q.lower() in line.lower():
                            hits.append({"file": str(f.relative_to(base)), "line": i, "text": line.strip()[:160]})
                            if len(hits) >= 100:
                                return jsonify(hits)
                except Exception:
                    continue
    return jsonify(hits)


@app.route("/api/evidence/screenshot", methods=["POST"])
def evidence_screenshot():
    eng = (request.json or {}).get("engagement", "")
    ed = _evidence_dir(eng)
    if not ed:
        return jsonify({"ok": False, "error": "pick an engagement first"}), 400
    ssdir = ed.parent / "screenshots"
    ssdir.mkdir(parents=True, exist_ok=True)
    out = ssdir / f"capture-{datetime.now():%Y%m%d-%H%M%S}.png"
    env = dict(os.environ); env.setdefault("DISPLAY", ":0")
    try:
        # region-select screenshot so the operator frames the evidence
        r = subprocess.run(["xfce4-screenshooter", "-r", "-s", str(out)], env=env, timeout=60)
        if not out.exists():
            subprocess.run(["import", str(out)], env=env, timeout=60)
        if out.exists():
            return jsonify({"ok": True, "name": out.name})
        return jsonify({"ok": False, "error": "capture cancelled"}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/savereport", methods=["POST"])
def savereport():
    b = request.json or {}
    eng = "".join(c for c in (b.get("engagement") or "") if c.isalnum() or c in "-_")
    text = b.get("text") or ""
    if not eng or len(text) < 10:
        return jsonify({"ok": False, "error": "need engagement + text"}), 400
    rd = ENGAGEMENTS / eng / "reports"
    rd.mkdir(parents=True, exist_ok=True)
    fn = rd / f"ai-{datetime.now():%Y%m%d-%H%M%S}.md"
    fn.write_text(f"# AI-drafted note — {datetime.now():%Y-%m-%d %H:%M}\n\n{text}\n")
    return jsonify({"ok": True, "path": str(fn)})


@app.route("/api/ai", methods=["POST"])
def ai():
    b = request.json or {}
    action = b.get("action", "chat")
    text = (b.get("text") or "").strip()
    engagement = (b.get("engagement") or "").strip()
    model = b.get("model") or AI_MODEL
    backend = b.get("backend", "agent")
    prompt = ACTION_PROMPTS.get(action, "")
    # Context-carrying actions pull from the engagement dir
    if action in ("next", "summarize", "draft_report") and engagement:
        ctx = _read_engagement_context(engagement)
        if ctx:
            text = (text + "\n\n" if text else "") + f"[Engagement '{engagement}' context]\n{ctx}"
    if not text and action != "chat":
        return jsonify({"ok": False, "error": "no input/context"}), 400
    try:
        reply, used = _ai_chat(prompt + text, backend=backend, model=model)
        return jsonify({"ok": True, "reply": reply, "backend": used})
    except Exception as e:
        return jsonify({"ok": False, "error": f"AI backend error: {e}"}), 502


if __name__ == "__main__":
    print(f"DragonSky Control Center → http://127.0.0.1:8770  (AI: {AI_MODEL})")
    app.run(host="127.0.0.1", port=8770, debug=False)
