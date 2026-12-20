-- When the person ticked "I agree to the terms and privacy policy" at sign-up
ALTER TABLE users ADD COLUMN terms_at INTEGER;
