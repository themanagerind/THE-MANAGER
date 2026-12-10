/** Razorpay Checkout — loads the gateway's own script on demand (never
 * bundled; it's small and only needed on the one screen that pays
 * online) and opens its modal. Resolves with the payment/order id pair
 * and Razorpay's signature once the user actually completes a payment;
 * rejects (not resolves with a failure flag) on cancel/dismiss/failure,
 * since there's nothing meaningful to hand back in that case. */

const CHECKOUT_SCRIPT_URL = "https://checkout.razorpay.com/v1/checkout.js";

interface RazorpaySuccessResponse {
  razorpay_order_id: string;
  razorpay_payment_id: string;
  razorpay_signature: string;
}

interface RazorpayOptions {
  key: string;
  amount: number; // paise
  currency: string;
  order_id: string;
  name: string;
  description?: string;
  theme?: { color?: string };
  handler: (response: RazorpaySuccessResponse) => void;
  modal?: { ondismiss?: () => void };
}

declare global {
  interface Window {
    Razorpay?: new (options: RazorpayOptions) => { open: () => void };
  }
}

let scriptLoadPromise: Promise<void> | null = null;

function loadCheckoutScript(): Promise<void> {
  if (window.Razorpay) return Promise.resolve();
  scriptLoadPromise ??= new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = CHECKOUT_SCRIPT_URL;
    script.onload = () => resolve();
    script.onerror = () => {
      scriptLoadPromise = null; // allow a retry on the next attempt
      reject(new Error("Couldn't load the payment gateway. Check your connection and try again."));
    };
    document.body.appendChild(script);
  });
  return scriptLoadPromise;
}

export async function openRazorpayCheckout(opts: {
  keyId: string;
  orderId: string;
  amountRupees: number;
  currency: string;
}): Promise<RazorpayVerifyParams> {
  await loadCheckoutScript();
  if (!window.Razorpay) throw new Error("Payment gateway failed to load.");

  return new Promise((resolve, reject) => {
    const razorpay = new window.Razorpay!({
      key: opts.keyId,
      amount: Math.round(opts.amountRupees * 100),
      currency: opts.currency,
      order_id: opts.orderId,
      name: "THE MANAGER",
      description: "Maintenance due payment",
      theme: { color: "#0A1F44" },
      handler: (response) => resolve(response),
      modal: { ondismiss: () => reject(new Error("Payment cancelled.")) },
    });
    razorpay.open();
  });
}

export type RazorpayVerifyParams = RazorpaySuccessResponse;
