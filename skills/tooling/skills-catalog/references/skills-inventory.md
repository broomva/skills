# Skills Inventory

> 127 skills across 23 category buckets, mirroring the `skills/<category>/` directory layout. Regenerated from the README discovery surface (canonical). Last updated: 2026-09-24.

## Governance & control — `skills/governance/` (14)

| Skill | What it does |
|---|---|
| `agentic-control-kernel` | Unifying control-systems metalayer for LLM-as-controller agent development |
| `architecture-design-principles` | Distilled architecture & design principles for building self-service developer platforms, control-plane / data-plane separation, and edge-centralized cross-cutting |
| `bstack` | bstack primer — the agent-readable contract for the Broomva Stack's twenty automation primitives (P1–P20) that turn an agent-driven workspace into a self-operating system (the primer skill; the bstack CLI is a separate clone + bootstrap product) |
| `correct` | Turn mistakes agents keep repeating into checks that make them impossible: two occurrences make a class, fix it at the highest level (architecture, types, a lint or CI check whose error names the fix, test, hook, prose last), prove it refuses a real past mistake and allows a control, keep a rule-to-enforcer registry. Ships the registry's runner: `correct.py init` sets a repository up with one proven rule, `correct.py check` replays every row against its real enforcer |
| `cross-review` | bstack P20 — Cross-Model Adversarial Review Gate |
| `dogfood` | Per-bstack-P11 reflex 7+16 — explicitly trigger the Dogfood Plan + per-stack cookbook + Dogfood Receipt sequence |
| `harness-engineering-playbook` | Implement OpenAI Harness Engineering practices in any repository — AGENTS.md, PLANS.md, deterministic smoke/test/lint harness commands, strict architecture |
| `keel` | Measures whether a codebase's verification is grounded in independent, real-world signals rather than circular self-checks |
| `unhobble` | Audit and rightsize a context surface against machine-enforced mechanisms, duplication, contradiction, and token-budget pressure |
| `legal-readiness` | Build or adversarially audit an evidence-first legal-readiness system for a software product, SaaS, AI app, API, marketplace, or website. Inventory every public and contractual claim; determine… |
| `spec-contract` | The content contract for a design doc — what must be IN it, as against make-spec which owns how it LOOKS. Synthesised from five primary sources read verbatim (Lynch/Refactoring English + his worked… |
| `autoreview` | Unattended multi-lens review of a plan, launch plan, spec, strategy doc, ADR or proposal. The autonomous counterpart to grill-with-docs: instead of interviewing the human, the agent asks the grilling… |
| `checkable` | State a problem as claims, the check behind each, the actions allowed and what stays unverified; a checker refuses the statement when it breaks an invariant |
| `agentic-engineering` | Assess whether a repository or multi-repository workspace can safely absorb more concurrent agent work. Find the constraint on useful delivery, propose specific repairs and drive authorized fixes… |

## Orchestration & autonomy — `skills/orchestration/` (15)

| Skill | What it does |
|---|---|
| `arc` | Run an unattended arc to a finished, clean end state as one invocation: artifact-checklist goal, fleet snapshot, research-instead-of-ask, fan-out by shape, cleanup end state |
| `autonomous` | Use when the user has agreed on a plan or selected from suggested options and wants the agent to execute the work autonomously without further instruction |
| `eve-forge` | Forge a personalized eve agent for a business end-to-end — absorb the business's artifacts, author the `agent/` dir, validate, and deploy |
| `governed-autonomy-loop` | Turn any work-queue + enforcement pipeline into a self-driving, self-healing, human-minimal autonomy loop with a control-systems safety envelope — a metacognitive governor that drives isolated arcs and never performs the irreversible act itself |
| `handback` | Terminal-message contract for an autonomous arc that has run out of agent-executable work and genuinely needs a human — a work order of imperative asks, each carrying a default so silence is never fatal |
| `handoff` | Fresh-session handoff doc drafting |
| `p9` | Something is running and you are stuck waiting on it — CI checks on a pushed PR, a deploy going out, a build, a slow migration or reindex |
| `persist` | bstack P12 — Persistent Loop Discipline |
| `role-x` | bstack P17 — Lens-Routed Request Articulation |
| `resume` | Restore an arc that was killed mid-flight by something external — API 529 / 500, ENOTFOUND, ConnectionRefused, an expired login, a laptop that slept, a Ctrl-C. The operator restarts, types `resume`… |
| `provider-manager` | Autonomous AI provider and subscription management toolkit. Enables seamless account discovery, credential switching, automated zero-touch browser-session OAuth re-authentication, and proactive… |
| `ctx-core` | The shared context core, phase 1: a read-only shared board. Hooks append each session's start, ARC-STATUS keyword and death to a per-scope log as structured fields only; SessionStart injects a factual brief of the other sessions on the same branch. Coordination only, not a security boundary |
| `fleet-reconcile` | **Deprecated** alias of `fleet` (renamed in fleet 0.6.0, BRO-3122); forwards its scripts there for one release |
| `fleet` | The Broomva fleet: every Claude Code and Paseo session, PR and loop the coordinators drive, and the workflows that manage it. reconcile is the hourly launchd tick (observe, classify, report, owner… |
| `align` | Align with the user on what to build before editing code using blast-radius-ordered declarative proposals, collapsed rationale/alternative foldouts, terse prefix-accept replies (like `3b`)… |

## Skill & prompt tooling — `skills/tooling/` (12)

| Skill | What it does |
|---|---|
| `audit-harness-usage` | Audit Codex, Claude, Gemini, and Cursor token/cost traces plus Antigravity quotas; emit JSON/CSV/text or a self-contained HTML insights dashboard—no CodexBar runtime dependency |
| `broomva-cli` | CLI for broomva.tech — manage prompts, skills, and context from the terminal |
| `disambiguate` | Rewrite a requirement so it can only be read one way, with a deterministic ambiguity checker for the mechanical layer |
| `make-spec` | Scaffold a substantive human-readable design doc (spec / plan / ADR / report / PR explainer) as native HTML using the workspace's canonical Broomva dark theme |
| `prompt-library` | Manage and retrieve reusable prompts from broomva.tech or any compatible prompt repository |
| `prove-the-negative` | Verify a claim whose evidence is an ABSENCE — pairs every denial with a positive control that must succeed, because "everything is denied" and "nothing ran at all" are the same observation; returns INVALID rather than PASS when the controls did not fire |
| `attempt-audit` | Find absence-assertions that carry no attempt-record — code returning the same empty value whether the work ran and found nothing or was skipped entirely |
| `skillify` | Skillify-as-a-verb — distill a working session (or a pointed-at chat history) into a permanent, TESTED, registered skill at the end of a workflow |
| `skills-catalog` | Canonical reference inventory of the 127 skills across 23 category buckets, with a Remotion video showcase generator and X thread copy |
| `mod-anything` | Change or extend software or a device the user owns but whose source they don't control (a desktop app, a website, a game, a device protocol, a CLI) by the cheapest route that reaches the idea. The… |
| `agent-native-apps` | Build an agent-native app — a small web app installed as its own macOS app (Dock icon, menu bar) through Electron app shims, with a T3 Code thread, Claude Code or Codex wired in as the app's agent behind a tiered, version-bound permission gate; ships a host kit, a scaffold, a validator and an end-to-end check |
| `post-quantum-migration` | Migrate a codebase toward post-quantum cryptography and show the evidence. Inventories where a repository names RSA, elliptic curves, Diffie-Hellman, old TLS versions and classical token algorithms… |

## Knowledge & memory — `skills/knowledge/` (9)

| Skill | What it does |
|---|---|
| `bookkeeping` | Universal knowledge engine — scores, promotes, and compounds knowledge across all sources into a permanent, query-able entity graph |
| `braindump` | Takes raw unstructured thoughts, voice transcript dumps, or stream-of-consciousness text and auto-files them into the right Obsidian vault folders with tags, |
| `ccr` | Reversible payload compression — shrink any blob before it enters context, while caching the original locally for byte-exact `retrieve(handle)` on demand; the payload-axis counterpart to `kg`'s retrieval axis |
| `colombia-conflict` | Knowledge engine over the Colombian Truth Commission report *Hay Futuro Si Hay Verdad* (2022) — findings, statistics, actor responsibilities, differential harms, lexicon, and the 67-recommendation non-repetición roadmap, with a kg/LLM-wiki retrieval engine and an `align` policy-vs-roadmap scorer |
| `comprehend` | Agent→human teach-to-mastery loop — stage-gated, active-recall driven, goal-bounded; the session does not end until your understanding is verified |
| `goodies` | Ingest, contextualize, and index curated resources into a public GitHub Pages vault with dynamic taxonomy and Knowledge Graph integration |
| `kg` | Load relevant entities from the bstack knowledge graph (research/entities/) for a given topic |
| `what` | Explain the *concepts* a session used, at the operator's register — ranked by what blocks understanding, anchored to where each term appeared, grounded in the knowledge graph; degrades to a re-pitch when the slice is short |
| `year-in-ai` | A Spotify-Wrapped-style retrospective of your year with AI agents, computed from local history across harnesses (Claude Code, Codex, T3, Conductor, Gemini CLI, bridged transcripts, exports). Two… |

## Research — `skills/research/` (2)

| Skill | What it does |
|---|---|
| `checkit` | Ingest-and-integrate an artifact someone points at with a terse, deliberately under-articulated directive — "check this out", "lets research this", "look into this", |
| `deep-dive-research-orchestrator` | Conduct comprehensive multi-dimensional research on any subject using coordinated AI research specialists |

## Strategy & decisions — `skills/strategy/` (6)

| Skill | What it does |
|---|---|
| `decision-log` | Captures a decision with context, alternatives considered, and rationale, then links it to the relevant project doc in the vault |
| `phronesis` | AI-native advisory practice for the Broomva ecosystem |
| `pre-mortem` | Assumes a project has already failed, works backward to identify the top causes, scores them by likelihood and impact, and outputs a mitigation plan |
| `premortem` | Run a premortem on any plan, launch, product, hire, strategy, or decision |
| `strategy-critique` | Reads a strategy doc and writes a red-team critique with gaps, risks, and missing assumptions |
| `agentic-leadership` | Work the way "The New Baseline" playbook describes: every delegated piece of work runs under a five-term contract (intent, bounds, evidence, escalation, review), attention is rationed to what can be… |

## Operating cadence — `skills/cadence/` (5)

| Skill | What it does |
|---|---|
| `drift-check` | Compares stated priorities against where time and effort actually went, and produces a strategy drift report |
| `morning-briefing` | Reads open action items, this week's priorities, and recent vault updates, then produces a focused "start your day" brief |
| `stakeholder-update` | Takes one set of project facts and generates three versions: technical for engineering, business-impact for leadership, and customer-facing for success teams |
| `weekly-review` | Scans the vault for updates from the past week, surfaces what changed, and flags what needs attention |
| `practice-loop` | Guide a 30-day experiment in how a person works with an agent. Track private check-ins and offer a small alternative when a selected pattern repeats. |

## Publishing & growth — `skills/publishing/` (9)

| Skill | What it does |
|---|---|
| `blog-post` | Full-stack blog post production — turns a topic, idea, or brief into a complete publishing package across written, social, and multimedia surfaces |
| `citable` | Make authored content survive both selection surfaces — human engagement and LLM retrieval for citation — with a linter encoding measured effect sizes |
| `content-creation` | Full-stack content creation pipeline: idea or reference to published blog post, audio narration, video, and social media distribution |
| `format-first` | Decide what SHAPE of content to make; refuses platform folklore with a linter encoding six claims traced to primary sources |
| `revenuecast` | revenuecast — turn a real-world capability into a self-demonstrating, high-throughput generative-AI revenue engine (the "Kleos" method) |
| `seo-llmeo` | SEO and LLM Engine Optimization (LLMEO) skill for BroomVA content |
| `social-intelligence` | Autonomous social engagement + knowledge extraction loop for Moltbook and X/Twitter |
| `warm-scout` | Human-paced multi-platform account warming, style scouting, comment-mining, and /checkit compounding loop driven through Interceptor in an isolated background window. Replaces prose-only warming… |
| `x-social-growth` | Run an X (Twitter) social-growth loop for any account: draft-only replies and originals, relationship memory, an idea harvest into /checkit, and a bilingual voice linter. Reads and publishes go… |

## Video & multimedia — `skills/video/` (9)

| Skill | What it does |
|---|---|
| `brainrot-for-good` | Produce high-retention, dopamine-aware video content using brainrot editing techniques — fast cuts, word-by-word captions, sound design, visual velocity, pattern |
| `content-engine` | Full-stack AI content studio — orchestrates visual DNA compilation, cinematic generation (via Higgsfield CLI or MCP), browser-automated tool execution, and |
| `creative-review` | Meta-review skill for validating generated creative assets (videos, images, designs) against a reference style brief |
| `launch-video` | Produce polished product launch videos using the Liquid Glass aesthetic — dark void backgrounds, 3D perspective floating UI panels, particle effects, spring |
| `ltx-video` | Set up, configure, and run LTX-2/LTX-2.3 (Lightricks) for AI video and audio generation |
| `video-cut` | Edit raw footage into a finished cut by conversation, fully local |
| `motion-lab` | Directed, reproducible code-first motion: a render-contract linter, a Playwright freeze-frame renderer with a labelled contact sheet and purity check, and drift-free motion math (beats, springs, GIF timing) |
| `reel-loop` | Run one short-form account as a loop: find the reels in a niche that broke out against their own creator's normal, take the best one apart (hook, structure, shots), write a new script in the… |
| `filmcraft` | Thin terminal-first video production router and delivery-gate runner uniting Broomva's modular video, motion, design, and audio skills without duplicating them. Dissects references… |

## Audio & music — `skills/audio/` (4)

| Skill | What it does |
|---|---|
| `livecoding` | Algorave-grade livecoded music workflow — TidalCycles patterns (Haskell DSL driving SuperDirt over OSC) + Hydra-synth visuals (browser or VS Code Simple Browser via a |
| `omnivoice` | Local TTS, voice cloning, voice design, and video dubbing via the OmniVoice Studio MCP server (open-source ElevenLabs alternative; nothing leaves the machine, runs on |
| `talkback` | Speak an explanation out loud while working in any project — tiered text-to-speech with a pluggable backend (ElevenLabs by default and quota-guarded, macOS `say` via `--fast` for free instant local… |
| `soundcraft` | Design and verify sound for short films, product demos, motion graphics and launch videos. Use for real-recording Foley, music ducking and voice clarity, loudness and true-peak checks, clipping or… |

## Design & brand — `skills/design/` (9)

| Skill | What it does |
|---|---|
| `arcan-glass` | BroomVA trademark web styling system — Arcan Glass design language for Next.js + Tailwind v4 + shadcn/ui projects |
| `brand-icons` | Brand icon and visual identity management for BroomVA projects |
| `broomva-design` | Applies Broomva's platform-neutral blue-axis foundation across digital products, with general web primitives and an optional agentic-work extension |
| `design-distill` | Distill a visual style from reference sites/products into a validated dual-mode design system and a ready-to-run Claude Design handoff — a composition skill, not a reimplementation |
| `design-engineering` | Carry design decisions from reference or canvas into accessible, tested interfaces using a portable DESIGN.md |
| `tekton` | Tekton — the shared architecture-intent substrate for co-designing systems with the agent |
| `unslop` | Remove the vibecoded / AI-slop look from any frontend codebase at the root, autonomously — full-repo survey with root-cause attribution, substance tells, and a deterministic crafted-floor gate; composes the impeccable detector |
| `liquid-midnight` | Build or restyle anything in Liquid Midnight. The look: Apple Midnight blue-black grounds (hue 245-252, never purple), liquid glass rimmed in travelling liquid metal (a conic chrome edge with cyan… |
| `liquid-dawn` | Build or restyle anything in Liquid Dawn, the calm daylight sibling of Liquid Midnight. The look: warm paper grounds (Dawn, primary) and a sea-slate Dusk mode; nature drawn in type (lagoon caustics… |

## Finance & payments — `skills/finance/` (4)

| Skill | What it does |
|---|---|
| `finance-substrate` | Personal finance and tax management substrate for Colombian residents |
| `haima` | Agentic finance engine for the Agent OS — x402 machine-to-machine payments, on-chain settlement, per-task revenue billing, and wallet management |
| `investment-management` | Investment management skill — portfolio construction, analysis, and execution |
| `wealth-management` | Wealth management, financial planning, and investment analytics skill |

## Compute infrastructure — `skills/compute/` (5)

| Skill | What it does |
|---|---|
| `agentic-vps` | Provision and harden a fresh Linux VPS into an autonomous-agent dev host using the capability-preserving model — the box IS the sandbox: full agent autonomy inside it |
| `colab-remote` | Orchestrate Google Colab Pro/Pro+ GPU instances as remote training backends via SSH |
| `fleet-host` | Grow and shrink an agent fleet by GCP VMs: one command adds a private, agentic-vps-hardened host with per-host revocable credentials; one removes it with every revocation proven |
| `forkable-shell` | Give an agent session a disposable sandboxed bash shell whose entire filesystem is one JSON file — snapshot, fork, branch and resume a workspace at ~0.24ms per fork instead of seconds per container |
| `remote-gpu` | Orchestrate a headless GPU server (NUC, cloud VM, or any SSH-accessible machine) from a local Mac or workstation |

## Model runtimes — `skills/models/` (2)

| Skill | What it does |
|---|---|
| `bitnet` | Microsoft BitNet — 1-bit LLM setup, inference, and benchmarking on CPU |
| `heretic-abliteration` | Heretic — fully automatic LLM censorship removal (abliteration) and serving the result via Ollama |

## Messaging channels — `skills/messaging/` (3)

| Skill | What it does |
|---|---|
| `claude-code-channels` | Set up Claude Code messaging channels for Telegram and Discord — bot creation, plugin installation, token configuration, access control (pairing, allowlists, guild |
| `claude-remote-sessions` | Per-channel remote sessions for Claude Code via Discord and Telegram — each channel, thread, or chat gets its own isolated Claude Code session via tmux, with |
| `openwa-t3` | Wire an existing T3 agent thread to one WhatsApp chat through OpenWA signed webhooks and its existing MCP bridge. USE WHEN asked to connect WhatsApp to T3, configure OpenWA thread replies, enable… |

## Robotics — `skills/robotics/` (2)

| Skill | What it does |
|---|---|
| `capx-agentic-robotics` | Agentic robotics with CaP-X — LLM-driven robot manipulation via code generation |
| `orcahand` | Full-stack skill for the ORCA Hand — 17-DOF tendon-driven robotic hand (ETH Zurich) |

## Aerospace & RF — `skills/aerospace/` (2)

| Skill | What it does |
|---|---|
| `openrocket-sim` | Headless rocket design, simulation, and optimization using OpenRocket's Java core engine |
| `sdr-satellite` | Software-defined radio (SDR) and satellite reception toolkit — what to install, what you can hear from space, and how to compose the open-source stack (SatDump, |

## Neuroscience & BCI — `skills/neuroscience/` (3)

| Skill | What it does |
|---|---|
| `tribe-v2-agent-alignment` | Use Meta's TRIBE v2 brain encoder to validate cortical alignment of AI model representations (LLaMA, V-JEPA2, Wav2Vec, or any encoder) and inform model selection in |
| `tribe-v2-bci-applied` | Applied BCI research and neuro-informed content optimization using Meta's TRIBE v2 brain encoder |
| `tribe-v2-neuroscience` | In-silico neuroscience experiments using Meta's TRIBE v2 (TRansformer for In-silico Brain Experiments) |

## Healthcare — `skills/healthcare/` (2)

| Skill | What it does |
|---|---|
| `founder-mode-oncology` | Personalized cancer treatment navigation — maximal diagnostics, parallel therapy, therapeutic development, structure-based protein design |
| `health` | Personal health knowledge graph — local-first ingest of Garmin (Apple Health, Whoop, Oura, CGM in v2+) traces into SQLite, projected to Obsidian daily-note |

## Science — `skills/science/` (1)

| Skill | What it does |
|---|---|
| `ocean-genomics` | Comprehensive bioinformatics and ocean genomics skill for eDNA metabarcoding, metagenomics, protein structure prediction, and marine biodiversity analysis |

## Simulation — `skills/simulation/` (4)

| Skill | What it does |
|---|---|
| `data-provider` | Turn a question about the world into a table Parallax can accept, with every field typed observed or simulated at the moment it is written. Records findings against the artifact they were read from, hashes it, judges each column by rule, and emits the exact `parallax propose` invocation |
| `parallax` | Drive Parallax — the ontology simulation layer: propose an ontology from a context, a human accepts it before anything runs, then roll it forward with every answer typed observed or simulated. Ships the runtime it drives at `runtime/`, so installing the skill installs the layer |
| `sourcer` | Crawl a set of sites into a verified entity graph — companies, the people who run them, the relationships between them — where every claim points at the bytes it came from and nothing expands until… |
| `first-principles-sim` | Build a simulation in which the thing you see or hear is never drawn: model the mechanism (source, medium, interaction, state, observation), let the phenomenon come out of it, and prove each stated… |

## Commerce & procurement — `skills/commerce/` (3)

| Skill | What it does |
|---|---|
| `d1-cli` | Shop Tiendas D1 (Colombia) from the command line — search, resolve your nearest store, price a basket against its real stock, quote delivery; builds carts but never pays |
| `procurer` | Grounded procurement research for any real-world need |
| `swapit` | Stateful, local-first household toxics inventory + swap engine |

## Everyday utilities — `skills/utilities/` (2)

| Skill | What it does |
|---|---|
| `gasgo` | Find the cheapest fuel/GNCV near a Colombian location — engine over live per-station open data (SICOM GNCV via datos.gov.co) with an explicit freshness verdict and honest coordinate resolution (municipal-centroid distances shown approximate) |
| `alkosto-wait-optimizer` | Estimate optimal waiting time for Alkosto's "every 25/50 customers" promotion using either checkout-flow observations or winner announcement timestamps |

---

## Aggregates

- **Total skills**: 127
- **Total category buckets**: 23
- **Largest bucket**: Orchestration & autonomy (15)
- **Smallest buckets** (1): Science
- Taxonomy = the 23 `skills/<category>/` directory buckets. Install any skill path-independently: `npx skills add broomva/skills --skill <name>`.
