import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';

const CHECKOUT_SRC = 'https://checkout.razorpay.com/v1/checkout.js';

interface Order {
  order_id: string;
  amount_paise: number;
  currency: string;
  key_id: string;
  plan_id: string;
  plan_name: string;
  target_url: string;
}

interface PaymentResult {
  razorpay_order_id: string;
  razorpay_payment_id: string;
  razorpay_signature: string;
}

interface RazorpayInstance {
  open: () => void;
}

declare global {
  interface Window {
    Razorpay?: new (options: Record<string, unknown>) => RazorpayInstance;
  }
}

let loading: Promise<void> | null = null;

/** Razorpay's script is loaded on the first purchase only, never on page load. */
export function loadCheckout(): Promise<void> {
  if (window.Razorpay) return Promise.resolve();
  loading ??= new Promise<void>((resolve, reject) => {
    const script = document.createElement('script');
    script.src = CHECKOUT_SRC;
    script.onload = () => resolve();
    script.onerror = () => {
      loading = null; // let the next click try again
      script.remove();
      reject(new Error('The payment window could not be loaded. Check your connection or ad blocker and try again.'));
    };
    document.head.appendChild(script);
  });
  return loading;
}

/** Opens the payment window. Resolves to null when the customer closes it without paying. */
function collectPayment(order: Order): Promise<PaymentResult | null> {
  return new Promise((resolve, reject) => {
    if (!window.Razorpay) {
      reject(new Error('The payment window could not be loaded.'));
      return;
    }
    new window.Razorpay({
      key: order.key_id,
      order_id: order.order_id,
      amount: order.amount_paise,
      currency: order.currency,
      name: 'Dristik',
      description: order.plan_name,
      handler: (result: PaymentResult) => resolve(result),
      modal: { ondismiss: () => resolve(null) },
    }).open();
  });
}

async function purchase(planId: string): Promise<{ paid: boolean; message: string }> {
  // Load the script first, so a blocked script does not leave an abandoned order behind.
  await loadCheckout();
  const order = await api.post<Order>('/payments/create-order', { plan_id: planId, target_url: window.location.origin });
  const result = await collectPayment(order);
  if (!result) return { paid: false, message: 'Payment window closed. You have not been charged.' };
  try {
    const verified = await api.post<{ credits_added: number }>('/payments/verify-payment', {
      ...result,
      plan_id: order.plan_id,
      target_url: order.target_url,
    });
    return {
      paid: true,
      message:
        verified.credits_added > 0
          ? `Payment received. ${verified.credits_added.toLocaleString()} credits were added to your balance.`
          : `Payment received for ${order.plan_name}.`,
    };
  } catch {
    // The money has been taken. Razorpay's webhook also fulfils the order, so paying again would be wrong.
    throw new Error(
      `Your payment (${result.razorpay_payment_id}) went through but could not be confirmed yet. Do not pay again: refresh in a few minutes, and contact support with this ID if it is still missing.`,
    );
  }
}

export function useCheckout() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: purchase,
    retry: false,
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ['billing'] });
      void qc.invalidateQueries({ queryKey: ['payments'] });
    },
  });
}
