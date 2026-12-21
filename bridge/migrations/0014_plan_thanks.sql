-- The thank-you email after a first paid plan goes once per account: remember when it went. Accounts that already
-- have (or had) a plan when this runs are marked as thanked, so they never get it automatically (Armin writes to them
-- himself).
ALTER TABLE users ADD COLUMN plan_thanked_at INTEGER;
UPDATE users SET plan_thanked_at = strftime('%s', 'now') WHERE plan IS NOT NULL OR stripe_subscription IS NOT NULL;
