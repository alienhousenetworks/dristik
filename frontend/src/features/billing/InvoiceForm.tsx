import { useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState } from '@/components/states/DataStates';

/** Make a tax invoice (or receipt, when no GST was charged) for one paid order. */

interface Invoice {
  invoice_number: string;
  invoice_date: string;
  sac_code: string;
  order_id: string;
  plan_name: string;
  base_amount_inr: number;
  is_inter_state: boolean;
  cgst_amount_inr: number;
  sgst_amount_inr: number;
  igst_amount_inr: number;
  total_amount_inr: number;
  total_in_words: string;
  seller_details: Record<string, string>;
  buyer_details: Record<string, unknown>;
}

const FIELDS: [keyof Form, string, boolean][] = [
  ['order_id', 'Order ID (from your payment receipt)', true],
  ['customer_name', 'Your name', true],
  ['customer_email', 'Email', true],
  ['company_name', 'Company (optional)', false],
  ['gstin', 'GSTIN (optional)', false],
  ['state_code', 'State code, e.g. 29 (optional)', false],
  ['address', 'Billing address (optional)', false],
];
type Form = { order_id: string; customer_name: string; customer_email: string; company_name: string; gstin: string; state_code: string; address: string };
const inr = (n: number) => `₹${n.toLocaleString('en-IN')}`;

export function InvoiceForm({ defaultOrderId }: { defaultOrderId?: string }) {
  const [f, setF] = useState<Form>({ order_id: defaultOrderId ?? '', customer_name: '', customer_email: '', company_name: '', gstin: '', state_code: '', address: '' });
  const make = useMutation({
    mutationFn: () => {
      const body = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.trim() || undefined]));
      return api.post<Invoice>('/payments/invoice', body);
    },
  });
  const inv = make.data;
  return (
    <div className="rounded-card border border-line-subtle bg-surface p-6 text-[13px]">
      <h2 className="text-[15px] font-semibold text-ink-primary">Get an invoice</h2>
      <p className="mt-1 text-ink-secondary">Enter the order ID from a paid order. Your company and GSTIN appear on the invoice when given.</p>
      <form
        className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          make.mutate();
        }}
      >
        {FIELDS.map(([k, label, required]) => (
          <input
            key={k}
            className="rounded-control border border-line-subtle bg-surface px-2.5 py-1.5"
            aria-label={label}
            placeholder={label}
            type={k === 'customer_email' ? 'email' : 'text'}
            required={required}
            value={f[k]}
            onChange={(e) => setF({ ...f, [k]: e.target.value })}
          />
        ))}
        <button type="submit" className="rounded-control bg-accent px-4 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50 sm:col-span-2 sm:justify-self-start" disabled={make.isPending}>
          {make.isPending ? 'Making…' : 'Make invoice'}
        </button>
      </form>
      {make.error ? <ErrorState error={make.error} /> : null}
      {inv ? (
        <div className="mt-4 rounded-control border border-line-subtle p-4" id="dristik-invoice">
          <div className="flex flex-wrap justify-between gap-2">
            <div>
              <div className="font-semibold text-ink-primary">{inv.invoice_number}</div>
              <div className="text-[12px] text-ink-muted">{inv.invoice_date} · SAC {inv.sac_code} · Order {inv.order_id}</div>
            </div>
            <button type="button" className="rounded-control border border-line-subtle px-3 py-1 text-[12px] hover:bg-elevated print:hidden" onClick={() => window.print()}>Print or save as PDF</button>
          </div>
          <div className="mt-3 grid grid-cols-1 gap-3 text-[12px] sm:grid-cols-2">
            <Party title="From" details={inv.seller_details} />
            <Party title="To" details={inv.buyer_details} />
          </div>
          <table className="mt-3 w-full text-[12px]">
            <tbody className="divide-y divide-line-subtle">
              <tr><td className="py-1">{inv.plan_name}</td><td className="py-1 text-right tabular-nums">{inr(inv.base_amount_inr)}</td></tr>
              {inv.is_inter_state ? (
                inv.igst_amount_inr ? <tr><td className="py-1">IGST</td><td className="py-1 text-right tabular-nums">{inr(inv.igst_amount_inr)}</td></tr> : null
              ) : (
                <>
                  {inv.cgst_amount_inr ? <tr><td className="py-1">CGST</td><td className="py-1 text-right tabular-nums">{inr(inv.cgst_amount_inr)}</td></tr> : null}
                  {inv.sgst_amount_inr ? <tr><td className="py-1">SGST</td><td className="py-1 text-right tabular-nums">{inr(inv.sgst_amount_inr)}</td></tr> : null}
                </>
              )}
              <tr className="font-semibold"><td className="py-1">Total</td><td className="py-1 text-right tabular-nums">{inr(inv.total_amount_inr)}</td></tr>
            </tbody>
          </table>
          <p className="mt-1 text-[11px] text-ink-muted">{inv.total_in_words}</p>
        </div>
      ) : null}
    </div>
  );
}

function Party({ title, details }: { title: string; details: Record<string, unknown> }) {
  return (
    <div>
      <div className="text-ink-muted">{title}</div>
      {Object.entries(details)
        .filter(([, v]) => v !== null && v !== undefined && v !== '')
        .map(([k, v]) => (
          <div key={k} className="text-ink-primary">{String(v)}</div>
        ))}
    </div>
  );
}
