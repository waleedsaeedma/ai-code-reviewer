// The reviewer's answers → SAFE HTML for the chat panel. No "vscode" import → tested in Node.
// Safety first: ALL text is escaped before any formatting, so an answer can never inject a <script>.

export function escapeHtml(text: string): string {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
             .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

/** Inline formatting on ALREADY ESCAPED text: `code`, **bold**, line breaks. */
function inline(escaped: string): string {
  return escaped
    .replace(/`([^`\n]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\n/g, "<br>");
}

/** A small Markdown subset: ```code blocks```, `inline code`, **bold**, line breaks. */
export function renderMarkdown(text: string): string {
  // split on ``` : even parts are text, odd parts are code blocks
  return text.split("```").map((part, index) => {
    if (index % 2 === 1) {
      const code = part.replace(/^[\w+-]*\n/, "");             // drop a language name like "python"
      return `<pre><code>${escapeHtml(code.replace(/\n$/, ""))}</code></pre>`;
    }
    const trimmed = part.replace(/^\n+|\n+$/g, "");
    return trimmed ? `<p>${inline(escapeHtml(trimmed))}</p>` : "";
  }).join("");
}
