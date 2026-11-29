import { useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '@/api/client';
import { ErrorState } from '@/components/states/DataStates';
import { ScoreRing } from '@/components/trust/ScoreRing';

interface PublicGradeResult {
  domain?: string;
  score?: number | null;
  grade?: string | null;
  signals?: Record<string, unknown>;
}

export function PublicGraderPage() {
  const [url, setUrl] = useState('');

  const gradeMutation = useMutation({
    mutationFn: () => api.post<PublicGradeResult>('/public/grade', { website_url: url.trim() }),
  });

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (url.trim()) gradeMutation.mutate();
  };

  return (
    <div className="min-h-screen bg-canvas px-4 py-12">
      <div className="mx-auto max-w-2xl space-y-6">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="flex h-8 w-8 items-center justify-center rounded-[8px] bg-accent text-[14px] font-bold text-white">
              D
            </span>
            <span className="text-[16px] font-semibold text-ink-primary">Dristik Public Grader</span>
          </div>
          <Link to="/login" className="text-[13px] font-medium text-accent hover:underline">
            Sign in
          </Link>
        </div>

        <form
          onSubmit={handleSubmit}
          className="flex flex-col gap-3 rounded-card border border-line-subtle bg-surface p-6 sm:flex-row"
        >
          <input
            type="url"
            required
            placeholder="https://yourwebsite.com"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            className="flex-1 rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
          />
          <button
            type="submit"
            disabled={gradeMutation.isPending}
            className="rounded-control bg-accent px-5 py-2 text-[14px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
          >
            {gradeMutation.isPending ? 'Grading…' : 'Grade Website'}
          </button>
        </form>

        {gradeMutation.error ? <ErrorState error={gradeMutation.error} /> : null}

        {gradeMutation.data ? (
          <div className="space-y-4">
            <ScoreRing
              label={gradeMutation.data.domain ?? 'Public Website Signal'}
              value={{
                score: typeof gradeMutation.data.score === 'number' ? gradeMutation.data.score : null,
                grade: gradeMutation.data.grade,
              }}
            />
            <div className="rounded-card border border-line-subtle bg-surface p-5">
              <div className="flex items-center justify-between">
                <span className="text-[14px] font-semibold text-ink-primary">
                  Want full SEO, GEO, AEO & CRO evidence?
                </span>
                <Link
                  to="/signup"
                  className="rounded-control bg-accent px-4 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover"
                >
                  Create Enterprise Account
                </Link>
              </div>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}
