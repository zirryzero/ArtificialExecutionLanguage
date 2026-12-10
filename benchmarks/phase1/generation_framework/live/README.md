# Live Generation Results (`live_measured`)

**Status:** Empty in Phase 1B.

No live paid or local LLM generation benchmarks have been executed yet.
Live runs require:
1. Codex's verified `axl check` and `axl invoke` runtime supporting the promoted experimental frontends (`exp05`, `exp04`, `exp07`) and Phase 0 baselines (`infija`, `arbol`).
2. An external private held-out evaluation bundle outside this public repository (`AXL_HOLDOUT_PATH`).
3. Approved kernel-isolated execution (`SandboxConfig(require_approved_sandbox=True)` via verified Linux `bwrap` + `prlimit`, never trusting env vars) and Lead Architect approval of sandbox and oracle integrity.
4. Explicit human budget approval and SDK binding for remote GPT, Gemini, and Claude providers.
