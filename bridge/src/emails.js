// Emails to people, from hello@citrello.app with replies to Armin: the welcome email after sign-up (index.js:
// sendWelcome) and the thank-you email after a first paid plan (sendPlanThanks). The name comes from Google sign-in
// or Stripe's checkout; only its first word is used, and only when it looks like a name ("Hi," otherwise).
import { PLANS, COST } from "./credits.js";

const FREE_CREDITS = 100;  // every new account (migration 0005: bonus_credits default)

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

// A service email about the account, so it goes to everyone. Leads with the free paper check, then the free credits.
export function welcomeEmail(name) {
  const first = firstName(name);
  return {
    subject: "Thank you for joining Citrello",
    text: `Hi${first ? " " + first : ""},

Thank you for joining Citrello! I'm Armin, the founder. Writing papers and dealing with references is about to get easier than ever.

Start here: drop your article on https://citrello.app/check. In a few seconds it checks every reference and flags any that are made up, retracted or mistyped. It's free, and your paper never leaves your computer.

Then check your claims. Your account comes with ${FREE_CREDITS} free credits, so you can see whether each paper you cite really says what you wrote, and find a better reference when it doesn't. Open https://citrello.app/app to try it. Each cited paper checked uses ${COST.claim} credits.

If anything is confusing or missing, just reply. It comes straight to me.

Happy writing,
Armin
Founder, Citrello
https://citrello.app`,
  };
}
