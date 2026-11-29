import * as Dialog from '@radix-ui/react-dialog';

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel = 'Confirm',
  destructive = false,
  pending = false,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  description: string;
  confirmLabel?: string;
  destructive?: boolean;
  pending?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <Dialog.Root open={open} onOpenChange={(o) => (!o ? onCancel() : undefined)}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/35 backdrop-blur-[2px]" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-50 w-[92vw] max-w-md -translate-x-1/2 -translate-y-1/2 rounded-card border border-line-subtle bg-surface p-6 shadow-[var(--shadow-popover)]">
          <Dialog.Title className="text-[16px] font-semibold text-ink-primary">{title}</Dialog.Title>
          <Dialog.Description className="mt-2 text-[13px] text-ink-secondary">
            {description}
          </Dialog.Description>
          <div className="mt-5 flex items-center justify-end gap-2">
            <button
              type="button"
              disabled={pending}
              onClick={onCancel}
              className="rounded-control border border-line-subtle bg-surface px-3.5 py-1.5 text-[13px] font-medium text-ink-primary hover:bg-elevated"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={pending}
              onClick={onConfirm}
              className={`rounded-control px-3.5 py-1.5 text-[13px] font-medium text-white disabled:opacity-50 ${
                destructive
                  ? 'bg-[var(--sev-critical)] hover:opacity-90'
                  : 'bg-accent hover:bg-accent-hover'
              }`}
            >
              {pending ? 'Working…' : confirmLabel}
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
