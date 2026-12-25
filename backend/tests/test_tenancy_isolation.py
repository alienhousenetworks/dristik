import pytest
from app.tenancy.manager import tenant_manager
from app.domain.enums import DataResidency

def test_tenant_creation_and_domain_isolation():
    org_a = tenant_manager.register_organization(
        name="Acme Corp",
        slug="acme",
        allowed_domains=["acme.com", "app.acme.com"]
    )
    
    org_b = tenant_manager.register_organization(
        name="Globex Inc",
        slug="globex",
        allowed_domains=["globex.io"]
    )

    # Validate Acme domain access
    assert tenant_manager.validate_tenant_access(org_a.org_id, "https://acme.com/pricing") is True
    assert tenant_manager.validate_tenant_access(org_a.org_id, "https://app.acme.com/login") is True
    
    # Acme should NOT be allowed to audit Globex domain under its policy
    assert tenant_manager.validate_tenant_access(org_a.org_id, "https://globex.io") is False
    
    # Globex should NOT be allowed to audit Acme domain
    assert tenant_manager.validate_tenant_access(org_b.org_id, "https://acme.com") is False

def test_tenant_soft_delete_and_legal_hold():
    org = tenant_manager.register_organization(
        name="Compliance Org",
        slug="compliance"
    )

    # Place legal hold
    org.is_legal_hold = True
    with pytest.raises(PermissionError):
        tenant_manager.soft_delete_organization(org.org_id)

    # Remove legal hold and soft delete
    org.is_legal_hold = False
    assert tenant_manager.soft_delete_organization(org.org_id) is True
    assert tenant_manager.get_organization(org.org_id) is None
