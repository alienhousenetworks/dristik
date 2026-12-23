import { useState, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState } from '@/components/states/DataStates';

/** Team members of the signed-in organisation: invite, change role, remove. The server enforces who may do what. */

export interface OrgMember {
  user_id: string;
  email: string;
  full_name?: string | null;
  role: string;
  role_label?: string | null;
  mfa_enabled?: boolean;
  is_system?: boolean;
  is_active?: boolean;
  last_login_at?: string | null;
  auth_provider?: string | null;
}

export const STAFF_ROLES: { value: string; label: string; help: string }[] = [
  { value: 'admin', label: 'Admin', help: 'Manages the team, settings and billing' },
  { value: 'analyst', label: 'Analyst', help: 'Runs audits and prepares fixes' },
  { value: 'auditor', label: 'Auditor', help: 'Independently verifies fixes' },
  { value: 'viewer', label: 'Viewer', help: 'Read only' },
];

const input = 'w-full rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px] text-ink-primary';

export function MembersPanel({ members, currentUserId }: { members: OrgMember[]; currentUserId: string | null }) {
  const qc = useQueryClient();
  const refresh = () => void qc.invalidateQueries({ queryKey: ['orgs', 'me'] });
  const [form, setForm] = useState({ full_name: '', email: '', password: '', role: 'analyst' });
  const [confirmRemove, setConfirmRemove] = useState<string | null>(null);
  const resetMfa = useMutation({
    mutationFn: (id: string) => api.delete(`/orgs/me/members/${encodeURIComponent(id)}/mfa`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['orgs', 'me'] }),
  });

  const invite = useMutation({
    mutationFn: () => api.post('/orgs/me/members', form),
    onSuccess: () => {
      setForm({ full_name: '', email: '', password: '', role: 'analyst' });
      refresh();
    },
  });
  const changeRole = useMutation({
    mutationFn: (v: { id: string; role: string }) => api.patch(`/orgs/me/members/${encodeURIComponent(v.id)}`, { role: v.role }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/orgs/me/members/${encodeURIComponent(id)}`),
    onSuccess: () => {
      setConfirmRemove(null);
      refresh();
    },
  });

  return (
    <div className="space-y-4">
      <section className="rounded-card border border-line-subtle bg-surface" aria-label="Team members">
        <h2 className="border-b border-line-subtle px-5 py-3 text-[14px] font-semibold text-ink-primary">Team members ({members.length})</h2>
        {changeRole.error ? <div className="px-5 pt-3"><ErrorState error={changeRole.error} /></div> : null}
        {remove.error ? <div className="px-5 pt-3"><ErrorState error={remove.error} /></div> : null}
        <table className="w-full text-[13px]">
          <thead className="text-left text-[12px] text-ink-muted">
            <tr>
              <th className="px-5 py-2 font-medium">Name</th>
              <th className="px-3 py-2 font-medium">Role</th>
              <th className="px-3 py-2 font-medium">Two-factor</th>
              <th className="px-3 py-2 font-medium">Last sign-in</th>
              <th className="px-5 py-2" />
            </tr>
          </thead>
          <tbody className="divide-y divide-line-subtle">
            {members.map((m) => {
              const self = m.user_id === currentUserId;
              const locked = self || m.is_system || m.role === 'owner' || m.role === 'system_admin';
              return (
                <tr key={m.user_id}>
                  <td className="px-5 py-2">
                    <div className="text-ink-primary">
                      {m.full_name || m.email}
                      {self ? <span className="text-ink-muted"> (you)</span> : null}
                    </div>
                    <div className="text-[12px] text-ink-muted">
                      {m.email}
                      {m.auth_provider && m.auth_provider !== 'local' ? ` · signs in with ${m.auth_provider.toUpperCase()}` : ''}
                      {m.is_active === false ? ' · deactivated' : ''}
                    </div>
                  </td>
                  <td className="px-3 py-2">
                    {locked ? (
                      <span className="text-ink-secondary">{m.role_label ?? m.role}</span>
                    ) : (
                      <select
                        aria-label={`Role for ${m.email}`}
                        className="rounded-control border border-line-subtle bg-surface px-2 py-1 text-[13px] text-ink-primary"
                        value={m.role}
                        disabled={changeRole.isPending}
                        onChange={(e) => changeRole.mutate({ id: m.user_id, role: e.target.value })}
                      >
                        {STAFF_ROLES.some((r) => r.value === m.role) ? null : <option value={m.role}>{m.role_label ?? m.role}</option>}
                        {STAFF_ROLES.map((r) => (
                          <option key={r.value} value={r.value}>
                            {r.label}
                          </option>
                        ))}
                      </select>
                    )}
                  </td>
                  <td className="px-3 py-2 text-ink-secondary">
                    {(m.auth_provider ?? 'local') !== 'local' ? 'Via SSO' : m.mfa_enabled ? (
                      <span className="inline-flex items-center gap-2">
                        <span className="text-status-ok">On</span>
                        {locked ? null : (
                          <button type="button" className="text-[12px] hover:underline" disabled={resetMfa.isPending}
                            onClick={() => { if (window.confirm(`Reset two-factor for ${m.full_name ?? m.email}? They set it up again at next sign-in.`)) resetMfa.mutate(m.user_id); }}>
                            Reset
                          </button>
                        )}
                      </span>
                    ) : 'Off'}
                  </td>
                  <td className="px-3 py-2 text-ink-secondary">{m.last_login_at ? new Date(m.last_login_at).toLocaleDateString() : 'Never'}</td>
                  <td className="px-5 py-2 text-right">
                    {locked ? null : confirmRemove === m.user_id ? (
                      <span className="inline-flex gap-2">
                        <button type="button" className="text-[12px] font-medium text-status-failed hover:underline" disabled={remove.isPending} onClick={() => remove.mutate(m.user_id)}>
                          {remove.isPending ? 'Removing…' : 'Confirm remove'}
                        </button>
                        <button type="button" className="text-[12px] text-ink-secondary hover:underline" onClick={() => setConfirmRemove(null)}>
                          Cancel
                        </button>
                      </span>
                    ) : (
                      <button type="button" className="text-[12px] text-ink-secondary hover:text-status-failed hover:underline" onClick={() => setConfirmRemove(m.user_id)}>
                        Remove
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>

      <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Add a team member">
        <h2 className="text-[14px] font-semibold text-ink-primary">Add a team member</h2>
        <p className="text-[12px] text-ink-secondary">Creates their account with a starting password. Share it privately; they should change it after signing in.</p>
        <form
          className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            invite.mutate();
          }}
        >
          <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
            Full name
            <input className={input} required value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
          </label>
          <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
            Email
            <input className={input} type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          </label>
          <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
            Starting password
            <input className={input} type="password" autoComplete="new-password" required minLength={8} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
          </label>
          <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
            Role
            <select className={input} value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
              {STAFF_ROLES.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}: {r.help}
                </option>
              ))}
            </select>
          </label>
          <div className="flex items-center gap-3 sm:col-span-2">
            <button type="submit" disabled={invite.isPending} className="rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50">
              {invite.isPending ? 'Adding…' : 'Add member'}
            </button>
            {invite.isSuccess ? <span className="text-[12px] text-status-ok">Added</span> : null}
          </div>
        </form>
        {invite.error ? <div className="mt-3"><ErrorState error={invite.error} /></div> : null}
      </section>
    </div>
  );
}
