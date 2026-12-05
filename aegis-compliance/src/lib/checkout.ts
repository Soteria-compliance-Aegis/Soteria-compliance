/* Razorpay Standard Checkout: loads checkout.js on demand and runs one payment. */
import { createOrder, verifyPayment } from './portal'
import type { CheckoutResult, OrderInput } from './portal'

type RazorpayInstance = { open: () => void; on: (event: 'payment.failed', handler: (r: { error?: { description?: string } }) => void) => void }
declare global {
  interface Window {
    Razorpay?: new (options: Record<string, unknown>) => RazorpayInstance
  }
}

const SRC = 'https://checkout.razorpay.com/v1/checkout.js'

function loadScript(): Promise<void> {
  if (window.Razorpay) return Promise.resolve()
  return new Promise((resolve, reject) => {
    const el = document.createElement('script')
    el.src = SRC
    el.onload = () => resolve()
    el.onerror = () => {
      el.remove()
      reject(new Error('Could not load Razorpay Checkout. Check your connection.'))
    }
    document.body.appendChild(el)
  })
}

/** Resolves 'paid' only after the server verifies the signature, or 'dismissed' if the window is closed. */
export async function checkout(input: OrderInput): Promise<'paid' | 'dismissed'> {
  await loadScript()
  const order = await createOrder(input)
  return new Promise((resolve, reject) => {
    let failure = ''
    let verifying = false
    const rzp = new window.Razorpay!({
      key: order.key_id,
      order_id: order.order_id,
      amount: order.amount,
      currency: order.currency,
      name: 'Soteria',
      description: input.description,
      prefill: { name: input.customer_name, email: input.customer_email },
      handler: (result: CheckoutResult) => {
        verifying = true
        verifyPayment(result).then(
          () => resolve('paid'),
          (e: Error) => reject(new Error(`Payment ${result.razorpay_payment_id} was not verified: ${e.message} Check the Razorpay dashboard before retrying.`)),
        )
      },
      modal: {
        ondismiss: () => {
          if (verifying) return
          if (failure) reject(new Error(failure))
          else resolve('dismissed')
        },
      },
    })
    // Checkout stays open for a retry, so remember the reason and report it on close.
    rzp.on('payment.failed', (r) => {
      failure = `Payment failed: ${r.error?.description ?? 'unknown reason'}`
    })
    rzp.open()
  })
}
