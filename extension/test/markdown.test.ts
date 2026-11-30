// Answers → safe HTML. The most important test: nothing an answer says can become a real <script>.
import { strict as assert } from "node:assert";
import { test } from "node:test";
import { escapeHtml, renderMarkdown } from "../src/markdown";

test("HTML in an answer is shown as text, never run", () => {
  const html = renderMarkdown('Try <script>alert("x")</script> here');
  assert.ok(!html.includes("<script>"));
  assert.ok(html.includes("&lt;script&gt;"));
});

test("code blocks keep their code (escaped) and drop the language name", () => {
  const html = renderMarkdown("Fix:\n```python\nif a < b:\n    print('x')\n```\nDone.");
  assert.equal(html, "<p>Fix:</p><pre><code>if a &lt; b:\n    print(&#39;x&#39;)</code></pre><p>Done.</p>");
});

test("inline code, bold and line breaks", () => {
  assert.equal(renderMarkdown("Use `parse_number()` — **not** int().\nOK?"),
               "<p>Use <code>parse_number()</code> — <strong>not</strong> int().<br>OK?</p>");
});

test("bold markers inside a code block stay as they are", () => {
  assert.equal(renderMarkdown("```\n**x**\n```"), "<pre><code>**x**</code></pre>");
});

test("escapeHtml covers quotes too", () => {
  assert.equal(escapeHtml(`a"b'c&<>`), "a&quot;b&#39;c&amp;&lt;&gt;");
});
