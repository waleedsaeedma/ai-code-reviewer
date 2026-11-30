"""The reviewer BRAIN: graph, agents, merge, context engine.

It knows nothing about git, Streamlit or VS Code — the doors/ folder feeds it.
"""

import os
from pathlib import Path

# Settings: a door (e.g. the VS Code extension) can pass them as environment variables.
# Without them, these defaults are used — so the Streamlit page and the tests work as before.
CHAT_MODEL = os.getenv("AI_REVIEW_MODEL", "gpt-6.1-terra")              # specialist agents + answers
EMBED_MODEL = os.getenv("AI_REVIEW_EMBED_MODEL", "text-embedding-3-large")   # the code index
DATA_DIR = Path(os.getenv("AI_REVIEW_DATA_DIR",                           # where the code index lives
                          Path(__file__).resolve().parent.parent / "data"))
