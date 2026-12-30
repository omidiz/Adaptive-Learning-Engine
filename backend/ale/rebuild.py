"""Recreate all memory states from the review log: `python -m ale.rebuild`."""

from ale.db.session import session_factory
from ale.services.reviews import rebuild_memory_states

if __name__ == "__main__":
    with session_factory().begin() as session:
        print(f"Rebuilt {rebuild_memory_states(session)} memory states.")
