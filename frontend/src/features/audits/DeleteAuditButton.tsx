import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Trash2 } from 'lucide-react';
import { useNavigate } from '@/lib/projectRouting';
import { api } from '@/api/client';
import { ConfirmDialog } from '@/components/states/ConfirmDialog';

export function DeleteAuditButton({
  analysisId,
  label,
  redirectTo,
}: {
  analysisId: string;
  label: string;
  redirectTo?: string;
}) {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: () => api.delete<{ deleted: string }>(`/analyses/${analysisId}`),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['analyses'] });
      await queryClient.invalidateQueries({ queryKey: ['live-audit'] });
      setOpen(false);
      if (redirectTo) navigate(redirectTo);
    },
  });

  const name = label || analysisId;
  const failure = mutation.error instanceof Error ? mutation.error.message : '';

  return (
    <>
      <button
        type="button"
        onClick={() => {
          mutation.reset();
          setOpen(true);
        }}
        aria-label={`Delete audit ${name}`}
        title="Delete audit"
        className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1 text-[12px] text-ink-secondary hover:bg-elevated hover:text-[var(--sev-critical)]"
      >
        <Trash2 className="h-3.5 w-3.5" />
        Delete
      </button>
      <ConfirmDialog
        open={open}
        title="Delete this audit?"
        description={
          failure
            ? `Could not delete ${name}. ${failure}`
            : `Delete the audit for ${name}? This removes the run, its report, and its screenshots.`
        }
        confirmLabel="Delete"
        destructive
        pending={mutation.isPending}
        onConfirm={() => mutation.mutate()}
        onCancel={() => {
          if (!mutation.isPending) setOpen(false);
        }}
      />
    </>
  );
}
