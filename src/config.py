from src.state import Severity

# Shared by every LLM-backed node. The API key is read from GOOGLE_API_KEY.
MODEL_NAME = "gemini-3.8-flash"

# Identifies the user in the history store (config["configurable"]["user_id"]).
# TEMPORARY: a client that omits it shares this one user until real identification exists.
DEFAULT_USER_ID = "default-user"

# Maximum number of web sources kept from one search_web call.
MAX_WEB_SOURCES = 6

# Maximum number of times the planner may ask for research or user info before it
# has to deliver a final plan. Reset at the start of every follow_up run.
MAX_GAP_ROUNDS = 3

# Number of most recent trainings the training assessor sees by default.
RECENT_TRAININGS = 10

# Lowest diagnosis severity that makes the system plan again.
REPLAN_MIN_SEVERITY: Severity = "moderate"

# Where the CLI finds a `langgraph dev` server, and the graph's name in langgraph.json.
DEFAULT_SERVER_URL = "http://127.0.0.1:2024"
ASSISTANT_ID = "aasd"
