from app.seo.audit.orchestration.dag import AuditDAG

def test_audit_dag_structure():
    dag = AuditDAG()
    assert len(dag.nodes) >= 30
    ready = dag.get_ready_nodes(set())
    # Agent IDs are descriptive now ('01' became 'discovery_sitemap'); discovery must start first.
    assert ready and all(n.agent_id.startswith('discovery') for n in ready)
