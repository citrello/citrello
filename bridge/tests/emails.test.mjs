import { test } from "node:test";
import assert from "node:assert/strict";
import { firstName, thanksEmail, welcomeEmail } from "../src/emails.js";

test("first name from the checkout name, only when it looks like one", () => {
  assert.equal(firstName("Sam Taylor"), "Sam");
  assert.equal(firstName("  maría josé garcía "), "María");
  assert.equal(firstName("JEAN-LUC PICARD"), "Jean-luc");
  assert.equal(firstName("O'Neil"), "O'Neil");
  assert.equal(firstName("DeShawn Smith"), "DeShawn");
  for (const odd of ["", null, undefined, "J", "Dr.", "sam@example.com", "1234"]) assert.equal(firstName(odd), "", String(odd));
});

test("the email", () => {
  const m = thanksEmail("student", "sam taylor");
  assert.equal(m.subject, "Thank you for backing Citrello");
  assert.ok(m.text.startsWith("Hi Sam,\n\nI'm Armin, the founder of Citrello. Thank you for upgrading to the Student plan."));
  assert.match(m.text, /Your 1,000 credits for this month/);
  assert.match(m.text, /an AI like ChatGPT or Claude/);
  assert.ok(thanksEmail("researcher").text.startsWith("Hi,\n\n"));
  assert.match(thanksEmail("researcher").text, /4,000 credits/);
  assert.doesNotMatch(m.text, /PhD|first paying/);
});

test("the welcome email: the paper check first, then the free credits, no connectors", () => {
  const m = welcomeEmail("Sam Taylor");
  assert.equal(m.subject, "Thank you for joining Citrello");
  assert.ok(m.text.startsWith("Hi Sam,\n\nThank you for joining Citrello! I'm Armin, the founder."));
  assert.ok(m.text.indexOf("citrello.app/check") < m.text.indexOf("100 free credits"));
  assert.match(m.text, /uses 3 credits/);
  assert.doesNotMatch(m.text, /Claude|ChatGPT|connector/i);
  assert.ok(welcomeEmail().text.startsWith("Hi,\n\n"));
});
