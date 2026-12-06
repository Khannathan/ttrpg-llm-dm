"""LLM access: LM Studio client, model swapping, structured output, and a fake model."""

from app.config import LLMSettings


def make_llm_service(settings: LLMSettings):
    """Build the real LM Studio service, or the fake one when ``settings.fake`` is on."""
    if settings.fake:
        from app.llm.fake import FakeLLMService

        return FakeLLMService()
    from app.llm.structured import LMStudioService

    return LMStudioService(settings)
