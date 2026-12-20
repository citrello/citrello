// The thank-you email after a first paid plan (sent by index.js: sendPlanThanks). The name is the one the person
// gave at Stripe's checkout; only its first word is used, and only when it looks like a name ("Hi," otherwise).
import { PLANS } from "./credits.js";

export function firstName(name) {
  const w = String(name || "").trim().split(/\s+/)[0] || "";
  if (!/^\p{L}[\p{L}'’-]{0,29}$/u.test(w) || w.length < 2) return "";
  if (w === w.toLowerCase() || w === w.toUpperCase()) return w.charAt(0).toUpperCase() + w.slice(1).toLowerCase();
  return w;
}

export function thanksEmail(plan, name) {
  const p = PLANS[plan], first = firstName(name);
  return {
    subject: "Thank you for backing Citrello",
    text: `Hi${first ? " " + first : ""},

I'm Armin, the founder of Citrello. Thank you for upgrading to the ${p ? p.name : "paid"} plan.

${p ? `Your ${p.credits.toLocaleString("en-GB")} credits for this month are in your account now.\n\n` : ""}Quick question: how did you first hear about Citrello? Google, LinkedIn, an AI like ChatGPT or Claude, a friend or colleague, or somewhere else? Just reply to this email.

And if anything is confusing or missing, tell me. Replies come straight to me.

Thanks,
Armin
Founder, Citrello
https://citrello.app`,
  };
}
