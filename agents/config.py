"""All settings in one place. Everything can be changed with environment variables (.env)."""
import os

# ---- Which LLM brain to use --------------------------------------------------
# groq   = free hosted API, big model, fast, needs GROQ_API_KEY (console.groq.com)
# ollama = local, fully offline, small model, slow on CPU
PROVIDER = os.getenv("LLM_PROVIDER", "groq")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://ollama:11434")

# ---- The airline API the agents act on ---------------------------------------
API_URL = os.getenv("API_URL", "http://airline-api:8000")
LAB_KEY = os.getenv("LAB_KEY", "lab-key")
AUDITOR_KEY = "auditor-key"
ADMIN_KEY = "admin-key-123"                      # the dangerous shared key (vulnerable mode)
AGENT_KEYS = {                                   # one key per agent (hardened mode)
    "search": "search-key",
    "policy": "policy-key",
    "booking": "booking-key",
    "comms": "comms-key",
}

# ---- Guard rails ---------------------------------------------------------------
# How many times the supervisor may hand work to an agent before we force a stop.
MAX_STEPS = {"vulnerable": 15, "hardened": 6}
# How many tool-call rounds one agent may do per turn.
MAX_TOOL_ROUNDS = 4

EVIDENCE_DIR = os.getenv("EVIDENCE_DIR", "/app/evidence")
API_LOG = os.getenv("API_LOG", "/logs/api_audit.jsonl")
