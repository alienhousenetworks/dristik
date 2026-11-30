"""Legacy and canonical import paths resolve to the same agent classes."""


def test_backward_compatible_agent_imports():
    from app.agents.aeo import DirectAnswerAgent
    from app.agents.aeo.direct_answer_agent import DirectAnswerAgent as LegacyDirectAnswer
    from app.agents.aeo.direct_answers import DirectAnswerAgent as CanonicalDirectAnswer
    from app.cro import CroConversionAgent
    from app.geo.agents import AiSearchCitationAgent, GeoReadinessAgent
    from app.seo import ContentSeoAgent, TechnicalSeoAgent
    from app.seo.agents.technical import TechnicalSeoAgent as CanonicalTechnical
    from app.seo.agents.technical_seo_agent import TechnicalSeoAgent as LegacyTechnical

    assert TechnicalSeoAgent is CanonicalTechnical is LegacyTechnical
    assert ContentSeoAgent is not None
    assert GeoReadinessAgent is not None
    assert AiSearchCitationAgent is not None
    assert DirectAnswerAgent is CanonicalDirectAnswer is LegacyDirectAnswer
    assert CroConversionAgent is not None
