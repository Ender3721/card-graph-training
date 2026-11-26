"""Reference tokenizer for comparing retrieval contexts across student backends."""
from functools import lru_cache
import os
from pathlib import Path


@lru_cache(maxsize=1)
def get_encoding():
    import tiktoken

    os.environ["TIKTOKEN_CACHE_DIR"] = str(Path(__file__).resolve().parents[1] / ".cache" / "tiktoken")
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text):
    return len(get_encoding().encode_ordinary(text))
