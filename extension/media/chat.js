// The chat panel's own script (runs INSIDE the webview, like a tiny web page).
// It only draws what the extension sends, and sends back what you click or type.
// The message HTML is made safe by the extension (src/markdown.ts) before it arrives.

(function () {
  const vscode = acquireVsCodeApi();                  // the only way to talk to the extension
  const $ = (id) => document.getElementById(id);
  const input = $("question");

  function ask() {
    const text = input.value.trim();
    if (!text) return;
    vscode.postMessage({ type: "ask", text });
    input.value = "";
  }

  $("ask").addEventListener("click", ask);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {    // Enter sends, Shift+Enter = new line
      event.preventDefault();
      ask();
    }
  });
  $("submit").addEventListener("click", () => vscode.postMessage({ type: "submit" }));
  $("new").addEventListener("click", () => vscode.postMessage({ type: "newReview" }));

  window.addEventListener("message", (event) => {
    const message = event.data;
    if (message.type === "prefill") {                // "Ask about #2" from the list or the lightbulb
      input.value = message.text;
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
      return;
    }
    if (message.type !== "state") return;

    $("summary").textContent = message.summary;
    $("review").hidden = !message.hasReview;
    $("submit").disabled = !message.canSubmit;
    $("ask").disabled = message.thinking;
    $("thinking").hidden = !message.thinking;

    const box = $("messages");
    box.innerHTML = "";
    if (message.messages.length === 0 && message.hasReview) {
      box.innerHTML = '<div class="hint">Ask about any finding, e.g. “Why is #2 a problem?” or “Show me the fix for #1”.</div>';
    }
    for (const m of message.messages) {
      const div = document.createElement("div");
      div.className = `msg ${m.role}`;
      div.innerHTML = m.html;                          // already escaped by the extension
      box.appendChild(div);
    }
    box.lastElementChild?.scrollIntoView({ block: "end" });
  });

  vscode.postMessage({ type: "ready" });              // "send me the current state"
})();
