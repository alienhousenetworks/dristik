"""The execution manager and the specialist dependency order import cleanly."""
from app.orchestration.dependency_resolver import topological_waves
from app.orchestration.execution_manager import AnalysisOrchestrator, orchestrator


def test_execution_manager_and_dependency_order():
    assert isinstance(orchestrator, AnalysisOrchestrator)
    assert callable(topological_waves)
