"""Minimal check: one Gemini call with the Google Search grounding tool.

Run with: uv run --env-file .env python test.py
"""

from langchain_google_genai import ChatGoogleGenerativeAI

from src.config import MODEL_NAME

QUERY = "Who won last physics nobel price?"


def main() -> None:
    llm = ChatGoogleGenerativeAI(model="gemini-3.5-flash-lite").bind_tools([{"google_search": {}}])
    response = llm.invoke(QUERY)

    print(response.text)

    grounding = response.response_metadata.get("grounding_metadata") or {}
    print("\nqueries:", grounding.get("web_search_queries") or [])
    for chunk in grounding.get("grounding_chunks") or []:
        web = chunk.get("web") or {}
        print("-", web.get("title"), web.get("uri"))


if __name__ == "__main__":
    main()
