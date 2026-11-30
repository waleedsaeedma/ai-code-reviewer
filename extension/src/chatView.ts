// The "Ask the reviewer" panel in the sidebar: a small web page (a webview) inside VS Code.
// The page and the extension talk by messages:  page → {ask, submit, newReview, ready}
//                                               extension → {state, prefill}

import { randomBytes } from "node:crypto";
import * as vscode from "vscode";
import { escapeHtml, renderMarkdown } from "./markdown";
import type { Session } from "./session";

type ChatMessage = { role: "user" | "assistant" | "note"; html: string };

export class ChatView implements vscode.WebviewViewProvider {
  static readonly id = "aiReview.chat";
  private view?: vscode.WebviewView;
  private messages: ChatMessage[] = [];
  private reviewId?: string;
  private thinking = false;

  constructor(private readonly session: Session, private readonly mediaDir: vscode.Uri) {
    session.onChange(() => {
      if (session.review && session.review.id !== this.reviewId) {   // a NEW review → a fresh chat
        this.reviewId = session.review.id;
        this.messages = [];
      }
      this.post();
    });
  }

  resolveWebviewView(view: vscode.WebviewView): void {
    this.view = view;
    view.webview.options = { enableScripts: true, localResourceRoots: [this.mediaDir] };
    view.webview.html = this.page(view.webview);
    view.webview.onDidReceiveMessage((message) => this.received(message));
    view.onDidDispose(() => { this.view = undefined; });
  }

  /** "Ask about #2": open the chat and put "About #2: " in the question box. */
  async prefill(text: string): Promise<void> {
    await vscode.commands.executeCommand(`${ChatView.id}.focus`);
    this.view?.webview.postMessage({ type: "prefill", text });
  }

  /** A grey note in the chat, e.g. the summary after Submit. */
  note(text: string): void {
    this.messages.push({ role: "note", html: renderMarkdown(text) });
    this.post();
  }

  private async received(message: { type: string; text?: string }): Promise<void> {
    if (message.type === "ready") return this.post();
    if (message.type === "submit") return void vscode.commands.executeCommand("aiReview.submit");
    if (message.type === "newReview") return void vscode.commands.executeCommand("aiReview.newReview");
    if (message.type === "ask" && message.text?.trim()) return this.ask(message.text.trim());
  }

  /** Ask a question (from the page's Ask button — or the automatic demo recording). */
  async ask(question: string): Promise<void> {
    const review = this.session.review;
    if (!review || this.thinking) return;
    this.messages.push({ role: "user", html: `<p>${escapeHtml(question)}</p>` });
    this.thinking = true;
    this.post();
    try {
      const { answer } = await review.client.ask(review.id, question);
      this.messages.push({ role: "assistant", html: renderMarkdown(answer) });
    } catch (error) {
      this.messages.push({ role: "note", html: `<p>⚠️ ${escapeHtml((error as Error).message)}</p>` });
    } finally {
      this.thinking = false;
      this.post();
    }
  }

  /** Send everything the page needs to draw itself. */
  private post(): void {
    const review = this.session.review;
    const ids = review?.findings.map((f) => f.id) ?? [];
    const t = this.session.verdicts.tally(ids);
    const summary = review
      ? `${ids.length} finding(s) · ✅ ${t.genuine} · ❌ ${t.notBug} · ${t.open} to mark`
      : "No review open. Start one to ask questions about its findings.";
    this.view?.webview.postMessage({
      type: "state", hasReview: !!review, summary, thinking: this.thinking,
      canSubmit: !!review && t.genuine + t.notBug > 0, messages: this.messages,
    });
  }

  private page(webview: vscode.Webview): string {
    const nonce = randomBytes(16).toString("base64");    // only OUR script may run (Content Security Policy)
    const css = webview.asWebviewUri(vscode.Uri.joinPath(this.mediaDir, "chat.css"));
    const js = webview.asWebviewUri(vscode.Uri.joinPath(this.mediaDir, "chat.js"));
    return `<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; style-src ${webview.cspSource}; script-src 'nonce-${nonce}';">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="stylesheet" href="${css}"></head>
<body>
  <div id="summary">Loading…</div>
  <div id="messages"></div>
  <div id="thinking" class="thinking" hidden>The reviewer is thinking…</div>
  <div id="review">
    <textarea id="question" placeholder="Ask about a finding… (Enter = send, Shift+Enter = new line)"></textarea>
    <div class="row"><button id="ask">Ask</button></div>
    <div class="row" style="margin-top:6px"><button id="submit">Submit verdicts → BUGS.md</button></div>
  </div>
  <div class="row"><button id="new" class="secondary">New review…</button></div>
  <script nonce="${nonce}" src="${js}"></script>
</body></html>`;
  }
}
