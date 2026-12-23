import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { vi } from 'vitest';
import { api } from '@/api/client';
import { useCheckout } from './checkout';

const order = { order_id: 'order_1', amount_paise: 50000, currency: 'INR', key_id: 'rzp_test_x', plan_id: 'fix_pack_50', plan_name: 'Fix Pack', target_url: 'http://x' };
const paid = { razorpay_order_id: 'order_1', razorpay_payment_id: 'pay_1', razorpay_signature: 'sig' };

function setup(outcome: 'pay' | 'dismiss') {
  const options: Record<string, unknown>[] = [];
  window.Razorpay = class {
    constructor(private o: Record<string, unknown>) {
      options.push(o);
    }
    open() {
      if (outcome === 'pay') (this.o.handler as (r: typeof paid) => void)(paid);
      else (this.o.modal as { ondismiss: () => void }).ondismiss();
    }
  };
  const client = new QueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  return { options, hook: renderHook(() => useCheckout(), { wrapper }) };
}

afterEach(() => {
  delete window.Razorpay;
  vi.restoreAllMocks();
});

describe('checkout', () => {
  it('opens the order for payment and has the server verify the result', async () => {
    const post = vi.spyOn(api, 'post').mockImplementation(async (path: string) => (path.endsWith('create-order') ? order : { credits_added: 50 }) as never);
    const { hook, options } = setup('pay');
    hook.result.current.mutate('fix_pack_50');
    await waitFor(() => expect(hook.result.current.data?.message).toContain('50 credits were added'));
    expect(options[0]).toMatchObject({ key: 'rzp_test_x', order_id: 'order_1', amount: 50000 });
    expect(post).toHaveBeenLastCalledWith('/payments/verify-payment', { ...paid, plan_id: 'fix_pack_50', target_url: 'http://x' });
  });

  it('claims nothing when the window is closed without paying', async () => {
    const post = vi.spyOn(api, 'post').mockResolvedValue(order as never);
    const { hook } = setup('dismiss');
    hook.result.current.mutate('fix_pack_50');
    await waitFor(() => expect(hook.result.current.data).toEqual({ paid: false, message: expect.stringContaining('not been charged') }));
    expect(post).toHaveBeenCalledTimes(1);
  });

  it('warns against paying twice when a taken payment cannot be confirmed', async () => {
    vi.spyOn(api, 'post').mockImplementation(async (path: string) => {
      if (path.endsWith('create-order')) return order as never;
      throw new Error('502');
    });
    const { hook } = setup('pay');
    hook.result.current.mutate('fix_pack_50');
    await waitFor(() => expect(hook.result.current.error?.message).toMatch(/pay_1.*Do not pay again/));
  });
});
