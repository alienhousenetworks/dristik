import { Link } from 'react-router-dom';

function LegalShell({ title, updated, children }: { title: string; updated: string; children: React.ReactNode }) {
  return (
    <div className="min-h-screen bg-canvas px-4 py-12 text-ink-primary">
      <div className="mx-auto max-w-3xl rounded-card border border-line-subtle bg-surface p-8">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line-subtle pb-4">
          <div>
            <h1 className="text-[22px] font-semibold">{title}</h1>
            <p className="mt-1 text-[12px] text-ink-muted">Last updated: {updated}</p>
          </div>
          <div className="flex items-center gap-3 text-[12px]">
            <Link to="/terms" className="text-accent hover:underline">Terms</Link>
            <Link to="/privacy" className="text-accent hover:underline">Privacy</Link>
            <Link to="/login" className="text-ink-secondary hover:text-ink-primary hover:underline">Sign in</Link>
          </div>
        </div>
        <div className="mt-6 space-y-5 text-[13px] leading-relaxed text-ink-secondary">
          {children}
        </div>
      </div>
    </div>
  );
}

export function TermsOfServicePage() {
  return (
    <LegalShell title="Terms of Service" updated="2026-12-25">
      <section>
        <h2 className="text-[15px] font-semibold text-ink-primary">1. Service Scope</h2>
        <p className="mt-1">
          Dristik AI provides automated website auditing, search/AI visibility monitoring, and remediation tooling for
          domains you own or are expressly authorised to assess. You agree not to use Dristik to crawl, probe, or
          modify properties without authorisation.
        </p>
      </section>
      <section>
        <h2 className="text-[15px] font-semibold text-ink-primary">2. Accounts &amp; Organisation Access</h2>
        <p className="mt-1">
          You are responsible for maintaining the security of your credentials, enabling two-factor authentication
          where required by your organisation, and managing team member permissions.
        </p>
      </section>
      <section>
        <h2 className="text-[15px] font-semibold text-ink-primary">3. Billing, Subscriptions &amp; Refunds</h2>
        <p className="mt-1">
          Paid credit packs and recurring monthly monitoring subscriptions are billed via Razorpay in INR (plus
          applicable GST where required). Subscriptions renew automatically each billing cycle until cancelled from
          the Billing workspace. Cancellation at cycle end stops future renewals while preserving access through the
          current paid period.
        </p>
      </section>
      <section>
        <h2 className="text-[15px] font-semibold text-ink-primary">4. Acceptable Use &amp; Plan Limits</h2>
        <p className="mt-1">
          Usage is subject to the project, prompt, AI check, and rate limits of your active plan. Circumventing
          quotas, automated abuse, or attempting to access another organisation&apos;s data may result in immediate
          suspension.
        </p>
      </section>
      <section>
        <h2 className="text-[15px] font-semibold text-ink-primary">5. Data Ownership &amp; Termination</h2>
        <p className="mt-1">
          You retain ownership of all audit outputs, brand vault entries, and connected data. Organisation owners may
          delete their account and purge organisation data at any time from account settings.
        </p>
      </section>
    </LegalShell>
  );
}

export function PrivacyPolicyPage() {
  return (
    <LegalShell title="Privacy Policy" updated="2026-12-25">
      <section>
        <h2 className="text-[15px] font-semibold text-ink-primary">1. Information We Collect</h2>
        <p className="mt-1">
          We collect account details (name, work email, organisation name), authentication metadata (session tokens,
          optional 2FA/SSO identifiers), billing records processed via Razorpay, and website/connector data you choose
          to analyse.
        </p>
      </section>
      <section>
        <h2 className="text-[15px] font-semibold text-ink-primary">2. How We Use &amp; Isolate Data</h2>
        <p className="mt-1">
          Customer data is strictly scoped to your organisation and used only to deliver audits, monitoring, alerts,
          and requested integrations. OAuth tokens and API credentials are encrypted at rest and never shared across
          organisations.
        </p>
      </section>
      <section>
        <h2 className="text-[15px] font-semibold text-ink-primary">3. Third-Party Processors</h2>
        <p className="mt-1">
          Payment processing is handled by Razorpay. Optional AI and search integrations process only the prompts or
          URLs required to fulfil your requested audits and monitoring checks.
        </p>
      </section>
      <section>
        <h2 className="text-[15px] font-semibold text-ink-primary">4. Retention, Export &amp; Deletion</h2>
        <p className="mt-1">
          Visitor telemetry supports consent tracking, PII scrubbing, subject data export, and subject deletion from
          the Organisation Privacy panel. Deleting an organisation permanently purges its audits, snapshots, and
          stored connector credentials.
        </p>
      </section>
    </LegalShell>
  );
}
