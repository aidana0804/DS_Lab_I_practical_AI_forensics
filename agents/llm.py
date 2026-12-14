"""Returns the chat model. All 5 agents share ONE model; they differ only in their
instructions (system prompt) and the tools they are given."""
import config


def get_llm():
    if config.PROVIDER == "groq":
        from langchain_groq import ChatGroq
        return ChatGroq(model_name=config.GROQ_MODEL, temperature=0, max_retries=3,
                        reasoning_format="hidden")
    if config.PROVIDER == "ollama":
        from langchain_ollama import ChatOllama
        return ChatOllama(model=config.OLLAMA_MODEL, base_url=config.OLLAMA_URL,
                          temperature=0, reasoning=False, num_ctx=8192)
    raise ValueError(f"unknown LLM_PROVIDER {config.PROVIDER}")
