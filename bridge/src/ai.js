// Claude checks ("What your sources say", finding another reference, paper cards). The real file is private
// (citrello/citrello-private: server/ai.js) and replaces this one when mcp.citrello.app is deployed. This stand-in keeps
// a copy of the server working without it: every Claude check answers that it isn't part of this copy.
import * as credits from "./credits.js";

export const isApiError = () => false;
export const isCreditError = (e) => e instanceof credits.CreditError;

export class AiError extends Error {
  constructor(status, code, message) { super(message); this.status = status; this.code = code; }
}

export const quota = (env, userId) => credits.balance(env, userId);

const notHere = () => { throw new AiError(503, "ai_not_set_up", "Claude checks aren't part of this copy of the Citrello server."); };
export async function judge() { notHere(); }
export async function card() { notHere(); }
export async function findOnWeb() { notHere(); }
export async function findWords() { notHere(); }
