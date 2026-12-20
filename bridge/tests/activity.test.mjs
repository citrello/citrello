// node --test bridge/tests: the reasons recorded for failed connector requests (src/activity.js)
import test from "node:test";
import assert from "node:assert/strict";
import { errorKind, errorText } from "../src/activity.js";

test("a failed request gets a fixed reason, never its text", () => {
  const cases = [
    ["Error: File not found: C:\\Users\\x\\refs.bib", "file_not_found"],
    ["Error: From a web connector, only .bib, .ris files can be used.", "web_connector_file"],
    ["Error: This needs Citrello for desktop. In the web app, use the connector link in Settings instead.", "needs_desktop"],
    ["This needs Citrello open (it can only search...). Ask the user to open Citrello (citrello.app/app ...)", "needs_citrello_open"],
    ["Error: While Citrello isn't open, references can only be added by DOI or a doi.org/publisher link with the DOI in it.", "needs_citrello_open"],
    ["Error: Ask the user to import Zotero from the Citrello app (Library → Import).", "needs_the_app"],
    ["Error: Unrecognised file. Use RIS (.ris), BibTeX (.bib), CSL-JSON (.json) or EndNote XML (.xml).", "file_unreadable"],
    ["Error: No reference with key 'Smith2020'. Use search_references.", "not_in_library"],
    ["Error: The library is busy; try again in a moment.", "library_busy"],
    ["Error: Couldn't reach Zotero (timed out). Check your internet connection.", "online_lookup_failed"],
    ["Error: Give keys or a project.", "bad_input"],
    ["Error: something unexpected", "other"],
  ];
  for (const [text, kind] of cases) assert.equal(errorKind(text), kind, text);
});

test("the text is read from both kinds of failed reply", () => {
  assert.equal(errorText({ result: { content: [{ type: "text", text: "Error: x" }], isError: true } }), "Error: x");
  assert.equal(errorText({ content: [{ type: "text", text: "Error: y" }], isError: true }), "Error: y");
  assert.match(errorText({ error: { code: -32000, message: "boom" } }), /^protocol /);
});
