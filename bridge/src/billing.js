// Plans and payments through Stripe. The real file is private (citrello/citrello-private: server/billing.js) and
// replaces this one when mcp.citrello.app is deployed. This stand-in keeps a copy of the server working without it:
// the free credits work, plans can't be bought.
import { PLANS, CreditError, balance } from "./credits.js";

export async function info(env, userId) {
  return { ...(await balance(env, userId)),
           plans: Object.entries(PLANS).map(([id, x]) => ({ id, name: x.name, credits_per_month: x.credits, prices: {} })) };
}
const off = () => { throw new CreditError(503, "billing_off", "Plans aren't available in this copy of the Citrello server."); };
export async function checkout() { off(); }
export async function portal() { off(); }
export async function cancel() { off(); }
export async function webhook() { return { ignored: true }; }
