import hashlib
import math
import re

from backend.data_loaders.models import EMBEDDING_DIMENSIONS

LOCAL_EMBEDDING_MODEL = "velvet_lexical_v1"


def lexical_embedding(text: str) -> list[float] | None:
    """Build the reproducible local vector used by offline lore packs."""
    vector = [0.0] * EMBEDDING_DIMENSIONS
    for token in re.findall(r"[^\W_]+", text.casefold()):
        value = int.from_bytes(
            hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest(), "little"
        )
        vector[value % EMBEDDING_DIMENSIONS] += 1 if value >> 63 else -1
    length = math.hypot(*vector)
    return [value / length for value in vector] if length else None
