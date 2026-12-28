"""Student-scoped memory contract. Disabled memory always returns an empty list."""


def recall(conn) -> list[dict]:
    """Return id, kind and text for persona.student()."""
    return []


async def learn(message: str) -> list[dict]:
    """Return new records for persona.student() after a successful chat turn."""
    return []
