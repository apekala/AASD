"""Google Gemini embeddings used to index and retrieve shared research knowledge."""

from functools import lru_cache

from langchain_google_genai import GoogleGenerativeAIEmbeddings

from src.config import EMBEDDING_MODEL_NAME


@lru_cache(maxsize=1)
def _model() -> GoogleGenerativeAIEmbeddings:
    return GoogleGenerativeAIEmbeddings(
        model=EMBEDDING_MODEL_NAME,
        output_dimensionality=768,
    )


def embed_texts(texts: list[str]) -> list[list[float]]:
    return _model().embed_documents(texts)


async def embed_texts_async(texts: list[str]) -> list[list[float]]:
    return await _model().aembed_documents(texts)
