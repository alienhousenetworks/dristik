import { api } from './client';

export interface RootCauseImpact {
  impact_id?: string;
  root_cause_id?: string;
  finding_id?: string;
  category?: string;
  discipline?: string;
  title?: string;
  consequence?: string;
  affected_urls?: string[];
}

export interface RootCauseEntry {
  root_cause_id: string;
  title: string;
  description: string;
  primary_pillar: string;
  impacted_pillars: string[];
  severity: string;
  confidence: number;
  affected_urls: string[];
  finding_ids: string[];
  impacts: RootCauseImpact[];
  recommendation: string;
  verification_status: string;
}

export interface AuditRootCausesResponse {
  audit_id: string;
  total_root_causes: number;
  cross_pillar_count: number;
  root_causes: RootCauseEntry[];
}

export interface GateStatus {
  passed: boolean;
  status: string;
}

export interface AuditAssuranceResponse {
  audit_id: string;
  methodology_version: string;
  certification_status: string;
  publication_status: string;
  is_valid: boolean;
  three_stage_gates: {
    gate_1_data_integrity: GateStatus;
    gate_2_analytical_completeness: GateStatus;
    gate_3_publication_quality: GateStatus;
  };
  passed_checks: string[];
  failed_checks: string[];
  failure_reasons: string[];
  quality_gates: Record<string, unknown>;
  coverage: {
    discovered_urls: number;
    crawled_urls: number;
    analyzed_urls: number;
    failed_urls: number;
  };
  connectors: Array<Record<string, unknown>>;
  unavailable_connectors: string[];
}

export function getAuditScorecard(auditId: string) {
  return api.get<Record<string, unknown>>(`/audits/${encodeURIComponent(auditId)}/scorecard`);
}

export function getAuditCoverage(auditId: string) {
  return api.get<Record<string, unknown>>(`/audits/${encodeURIComponent(auditId)}/coverage`);
}

export function getAuditRootCauses(auditId: string) {
  return api.get<AuditRootCausesResponse>(`/audits/${encodeURIComponent(auditId)}/root-causes`);
}

export function getAuditAssurance(auditId: string) {
  return api.get<AuditAssuranceResponse>(`/audits/${encodeURIComponent(auditId)}/assurance`);
}

export function getReportValidation(auditId: string) {
  return api.get<Record<string, unknown>>(`/reports/${encodeURIComponent(auditId)}/validation`);
}
