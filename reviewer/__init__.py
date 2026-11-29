"""The reviewer BRAIN: graph, agents, merge, context engine.

It knows nothing about git or Streamlit — the doors/ folder feeds it.
"""

# The ONE place where the models are chosen. Change a model here = changed everywhere.
CHAT_MODEL = "gpt-6.1-terra"              # specialist agents + answering your questions
EMBED_MODEL = "text-embedding-3-large"    # the code index (same model the course used)
