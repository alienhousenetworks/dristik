import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';

const { post } = vi.hoisted(() => ({
  post: vi.fn(async () => ({
    invoice_number: 'RCPT-DRK-2026-ABC', invoice_date: '2026-12-16', sac_code: '998314', order_id: 'order_1', plan_name: 'Growth audit', base_amount_inr: 4999,
    is_inter_state: false, cgst_amount_inr: 0, sgst_amount_inr: 0, igst_amount_inr: 0, total_amount_inr: 4999, total_in_words: 'Four thousand nine hundred ninety nine rupees',
    seller_details: { name: 'Dristik' }, buyer_details: { name: 'Asha' },
  })),
}));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, post } };
});

import { InvoiceForm } from './InvoiceForm';

test('sends only filled fields and shows the invoice', async () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <InvoiceForm />
    </QueryClientProvider>,
  );
  fireEvent.change(screen.getByLabelText('Order ID (from your payment receipt)'), { target: { value: ' order_1 ' } });
  fireEvent.change(screen.getByLabelText('Your name'), { target: { value: 'Asha' } });
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'asha@example.com' } });
  fireEvent.click(screen.getByRole('button', { name: 'Make invoice' }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith('/payments/invoice', {
      order_id: 'order_1', customer_name: 'Asha', customer_email: 'asha@example.com',
      company_name: undefined, gstin: undefined, state_code: undefined, address: undefined,
    }),
  );
  expect(await screen.findByText('RCPT-DRK-2026-ABC')).toBeInTheDocument();
  expect(screen.queryByText('CGST')).not.toBeInTheDocument();
});
