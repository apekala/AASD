from src.state import Severity

# Shared by every LLM-backed node. The API key is read from GOOGLE_API_KEY.
MODEL_NAME = "gemini-3.8-flash"

# Embedding model
EMBEDDING_MODEL_NAME = "gemini-embedding-001"

# Default and maximum number of stored knowledge items returned by search_knowledge.
KNOWLEDGE_RESULTS = 5
MAX_KNOWLEDGE_RESULTS = 10
# Minimum semantic similarity score for a stored knowledge result to be returned.
MIN_KNOWLEDGE_SCORE = 0.65

# Maximum number of web sources kept from one search_web call.
MAX_WEB_SOURCES = 6

# Maximum number of times the planner can ask for user information before it must
# return a final plan. Reset at the start of each follow_up run.
MAX_GAP_ROUNDS = 3

# Maximum graph steps of the planner tool loop (2 steps per tool round).
# Reaching this limit raises GraphRecursionError.
PLANNER_RECURSION_LIMIT = 11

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
