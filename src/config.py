from src.state import Severity

# Shared by every LLM-backed node. The API key is read from GOOGLE_API_KEY.
MODEL_NAME = "gemini-3.8-flash"

# Embedding model
EMBEDDING_MODEL_NAME = "gemini-embedding-001"

# Maximum number of web sources kept from one search_web call.
MAX_WEB_SOURCES = 6

# Maximum number of times the planner may ask for research or user info before it
# has to deliver a final plan. Reset at the start of every follow_up run.
MAX_GAP_ROUNDS = 3

# Number of most recent trainings the training assessor sees by default.
RECENT_TRAININGS = 10

# Maximum graph steps of the training assessor's tool loop (2 steps per tool round).
# Reaching it raises GraphRecursionError.
ASSESS_RECURSION_LIMIT = 11

# Lowest diagnosis severity that makes the system plan again.
REPLAN_MIN_SEVERITY: Severity = "moderate"

# Where the CLI finds a `langgraph dev` server, and the graph's name in langgraph.json.
DEFAULT_SERVER_URL = "http://127.0.0.1:2024"
ASSISTANT_ID = "aasd"
