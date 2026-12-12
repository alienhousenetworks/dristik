import { useState } from 'react';
import { useNavigate } from '@/lib/projectRouting';
import { ErrorState } from '@/components/states/DataStates';
import { useCreateProject, useMarketCatalogue } from './api';
import { useProjectStore } from '@/stores/projectStore';

export function CreateProjectForm({ initialDomain = '', onCreated }: { initialDomain?: string; onCreated?: (id: string) => void }) {
  const navigate = useNavigate();
  const create = useCreateProject();
  const { data: catalogue } = useMarketCatalogue();
  const setActive = useProjectStore((s) => s.setActiveProject);
  const [domain, setDomain] = useState(initialDomain);
  const [name, setName] = useState('');
  const [country, setCountry] = useState('IN');
  const [device, setDevice] = useState('desktop');

  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        create.mutate(
          { primary_domain: domain.trim(), name: name.trim() || undefined, country, device },
          {
            onSuccess: (p) => {
              setActive(p.project_id);
              if (onCreated) onCreated(p.project_id);
              else navigate(`/projects/${p.project_id}?setup=1`);
            },
          },
        );
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="block">
          <span className="text-[12px] font-medium text-ink-secondary">Domain</span>
          <input
            required
            value={domain}
            onChange={(e) => setDomain(e.target.value)}
            placeholder="example.com"
            className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[13px]"
          />
        </label>
        <label className="block">
          <span className="text-[12px] font-medium text-ink-secondary">Project name (optional)</span>
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Defaults to the domain"
            className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[13px]"
          />
        </label>
        <label className="block">
          <span className="text-[12px] font-medium text-ink-secondary">Main market</span>
          <select
            value={country}
            onChange={(e) => setCountry(e.target.value)}
            className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[13px]"
          >
            {(catalogue?.countries ?? [{ code: 'IN', name: 'India' }, { code: 'US', name: 'United States' }]).map((c) => (
              <option key={c.code} value={c.code}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
        <label className="block">
          <span className="text-[12px] font-medium text-ink-secondary">Device</span>
          <select
            value={device}
            onChange={(e) => setDevice(e.target.value)}
            className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[13px]"
          >
            <option value="desktop">Desktop</option>
            <option value="mobile">Mobile</option>
          </select>
        </label>
      </div>
      {create.error ? <ErrorState error={create.error} /> : null}
      <button
        type="submit"
        disabled={create.isPending || !domain.trim()}
        className="rounded-control bg-accent px-4 py-2 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-60"
      >
        {create.isPending ? 'Creating…' : 'Create project'}
      </button>
    </form>
  );
}
