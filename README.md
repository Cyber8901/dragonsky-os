<div align="center">

# ◈ DragonSky OS

**An AI-augmented offensive-security workstation — built on Kali Linux.**

*A productivity platform for authorized penetration testing and bug bounty: it organizes the engagement, orchestrates the workflow, captures the evidence, and drafts the report — while keeping the operator in control.*

</div>

---

## Why this exists

Most security tooling adds *more tools*. The bottleneck for a working pentester or bug-bounty hunter isn't tools — it's **workflow**: staying organized across a target, not losing evidence, and turning findings into a clean report fast. DragonSky is built around that gap.

> **Design principle:** the AI *proposes*, the operator *approves*. Nothing fires at a target automatically. Scope is enforced by the platform.

---

## What it does

| Capability | Detail |
|---|---|
| 🧠 **AI Assistant** | Explains tool output, suggests next steps, summarizes scans, and drafts CWE/CVSS findings — backed by an authenticated Claude agent (fast) with a local Ollama fallback (offline). |
| 🔁 **Workflow Engine** | Named pipelines (Bug Bounty / Pentest) of reviewable steps: `project → scope → recon → discovery → evidence → AI report`. The operator runs and reviews each step; state persists per engagement. |
| 📂 **Engagement Workspace** | One-button project scaffolding (`scope / recon / scans / loot / evidence / reports …`), auto-organized. |
| 📎 **Evidence Manager** | Every launched tool auto-captures its output into the engagement, timestamped and **searchable**. Region-select screenshot capture for PoCs. Path-traversal-safe. |
| 🧰 **Tool Launcher** | Profile-aware (Bug Bounty / Pentest), ~40 whitelisted tools; commands are metachar-sanitized before launch. |
| 📄 **Reporting** | AI-drafted Markdown findings → saved into `reports/`, with a two-signal confirmation discipline. |
| 🖥️ **Premium desktop** | WhiteSur (macOS-style) theme, Picom glass compositor, Kitty + Powerlevel10k, custom obsidian dragon branding. |
| 💿 **Bootable ISO** | Full distro built with `live-build` — bakes in the desktop, dotfiles, themes, and the Control Center. |

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│  DragonSky Control Center  (Flask · localhost:8770)          │
│                                                              │
│   Dashboard · AI Assistant · Workflow Engine ·               │
│   Engagement Workspace · Evidence Manager · Tool Launcher    │
└───────────────┬──────────────────────────┬──────────────────┘
                │                          │
       ┌────────▼────────┐        ┌────────▼─────────┐
       │  AI backends    │        │  Engagement data │
       │  Claude agent   │        │  ~/.dragonsky/   │
       │  Ollama (local) │        │  engagements/…   │
       │  Fusion (:3737) │        │  scope·raw·report│
       └─────────────────┘        └──────────────────┘
```

- **Scope gate** — every engagement carries a `scope.txt`; the workflow refuses to advance past the scope step until it's set.
- **Whitelisted launcher** — tools are launched from a fixed allow-list; targets are sanitized of shell metacharacters (verified: injection attempts are rejected).
- **Evidence pipeline** — launch → output tee'd to `raw/` → searchable → fed to the AI report drafter.

---

## Screenshots

| The platform | The workflow, demonstrated |
|---|---|
| ![Control Center](screenshots/01-control-center.png) | ![Workflow demo](screenshots/02-workflow-demo.png) |
| **Premium desktop** | **AI drafting a finding, live** |
| ![Desktop](screenshots/03-desktop.png) | ![AI live](screenshots/04-ai-live.png) |

---

## Demonstrated end-to-end

The platform ships with a **Demo Mode** (fabricated data, no real targets) that walks the full loop:

1. Seeds a sample engagement with recon output, scan results, and loot.
2. Marks the workflow pipeline complete.
3. The AI reads the evidence and produces a prioritized, CWE/CVSS-scored findings report — respecting a two-signal confirmation rule.

```bash
dragonsky-control            # launches the Control Center
# then click ▶ Demo Mode  (or open http://127.0.0.1:8770/?demo=1)
```

---

## Stack

`Python · Flask · psutil` · `Kali Linux · XFCE · Picom · Kitty · Zsh/p10k` · `Ollama · Claude agent` · `live-build`

## Scope & ethics

Built for **authorized** testing only — pentests with a signed engagement and bug-bounty programs with published scope. The scope gate, whitelisted launcher, and "propose-don't-execute" AI design are deliberate guardrails.

---

<div align="center">
<sub>Designed & built by a security engineer — architecture, product, and implementation.</sub>
</div>
