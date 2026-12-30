"""Print every generated question and what became of it, as JSON: `python -m ale.judgements`.

For finding out what to improve in the request. It contains quotes from the material.
"""

import json
from dataclasses import asdict

from ale.api.deps import get_user_id
from ale.db.session import session_factory
from ale.services.drafts import get_quality, list_judgements


def main() -> None:
    with session_factory()() as session:
        user_id = get_user_id(session)
        report = {
            "quality": [asdict(quality) for quality in get_quality(session, user_id)],
            "questions": list_judgements(session, user_id),
        }
    # Escaped to ASCII, because PowerShell damages Persian text when redirecting to a file.
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
