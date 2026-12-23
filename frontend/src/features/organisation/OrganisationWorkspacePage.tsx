import { useEffect, useState } from "react";
import { ScopedToolsPanel } from '@/features/explore/ScopedToolsPanel';
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { PageHeader } from "@/components/shell/PageHeader";
import { ErrorState, LoadingSkeleton } from "@/components/states/DataStates";
import { SamlPanel } from "./SamlPanel";
import { ScimPanel } from "./ScimPanel";
import { WhiteLabelForm } from "./WhiteLabelForm";
import { MembersPanel, type OrgMember } from "./MembersPanel";
import { PortfolioPanel } from "./PortfolioPanel";
import { VisitorPrivacyPanel } from "./VisitorPrivacyPanel";
import { useAuth } from "@/features/auth-public/useAuth";
import { SecurityPanel } from "./SecurityPanel";

type OrgTab = "overview" | "white-label" | "sso" | "security";

interface OrgPayload {
  org_id?: string;
  org_name?: string;
  is_system?: boolean;
  members?: OrgMember[];
}

export function OrganisationWorkspacePage({
  initialTab = "overview",
}: {
  initialTab?: OrgTab;
}) {
  const [tab, setTab] = useState<OrgTab>(initialTab);
  useEffect(() => setTab(initialTab), [initialTab]);
  const orgQuery = useQuery({
    queryKey: ["orgs", "me"],
    queryFn: () => api.get<OrgPayload>("/orgs/me"),
    retry: false,
  });
  const me = useAuth().user;
  const myRole = orgQuery.data?.members?.find((m) => m.user_id === me?.user_id);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Organisation & Governance"
        description="Organisation identity, role visibility, white-label branding, and enterprise SSO/SCIM status."
      />

      <div
        className="flex flex-wrap gap-1 border-b border-line-subtle pb-2"
        role="tablist"
      >
        {(
          [
            ["overview", "Overview & Members"],
            ["white-label", "White-Label Branding"],
            ["sso", "SSO / SCIM"],
            ["security", "Sign-in security"],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            role="tab"
            type="button"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={`rounded-control px-3 py-1.5 text-[12px] font-medium ${
              tab === id
                ? "bg-accent-soft text-accent"
                : "text-ink-secondary hover:bg-elevated hover:text-ink-primary"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === "security" ? (
        <SecurityPanel canManage={Boolean(me?.permissions?.includes("org:manage"))} />
      ) : tab === "sso" ? (
        <div className="space-y-4">
          <SamlPanel />
          <ScimPanel />
        </div>
      ) : tab === "white-label" ? (
        <WhiteLabelForm />
      ) : orgQuery.isLoading ? (
        <LoadingSkeleton rows={4} />
      ) : orgQuery.error ? (
        <ErrorState
          error={orgQuery.error}
          onRetry={() => void orgQuery.refetch()}
        />
      ) : (
        <div className="space-y-4">
          <div className="rounded-card border border-line-subtle bg-surface p-5">
            <dl className="grid grid-cols-1 gap-4 sm:grid-cols-3 text-[13px]">
              <div>
                <dt className="text-[11px] text-ink-muted">Organisation</dt>
                <dd className="mt-0.5 font-semibold text-ink-primary">
                  {orgQuery.data?.org_name ?? "—"}
                </dd>
              </div>
              <div>
                <dt className="text-[11px] text-ink-muted">Your Role</dt>
                <dd className="mt-0.5 text-ink-primary">
                  {myRole?.role_label ?? myRole?.role ?? me?.role ?? "—"}
                </dd>
              </div>
              <div>
                <dt className="text-[11px] text-ink-muted">Members</dt>
                <dd className="mt-0.5 tabular-nums font-mono text-ink-primary">
                  {orgQuery.data?.members?.length ?? "—"}
                </dd>
              </div>
            </dl>
          </div>
          <MembersPanel
            members={orgQuery.data?.members ?? []}
            currentUserId={me?.user_id ?? null}
          />
          <PortfolioPanel />
          <VisitorPrivacyPanel />
        </div>
      )}
      <ScopedToolsPanel
        title="Organisation API Operations"
        description="List accessible organisations via the workspace API."
        prefixes={['/orgs']}
        scope="workspace"
      />
    </div>
  );
}
