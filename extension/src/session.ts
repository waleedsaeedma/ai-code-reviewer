// The ONE place that knows "the review you are working on" + your marks.
// The sidebar, the colored lines and the lightbulb all listen to onChange, so they always agree.

import * as vscode from "vscode";
import type { ActiveReview } from "./review";
import { Verdict, Verdicts } from "./verdicts";

export class Session implements vscode.Disposable {
  review?: ActiveReview;
  verdicts = new Verdicts();
  private readonly changed = new vscode.EventEmitter<void>();
  readonly onChange = this.changed.event;

  start(review: ActiveReview | undefined): void {
    this.review = review;
    this.verdicts = new Verdicts();                 // a new review starts with no marks
    // "when" rules in package.json (e.g. show the Submit button) read this context key
    vscode.commands.executeCommand("setContext", "aiReview.hasReview", review !== undefined);
    this.changed.fire();
  }

  mark(id: number, verdict: Verdict | undefined, reason?: string): void {
    if (verdict) this.verdicts.set(id, verdict, reason);
    else this.verdicts.unset(id);
    this.changed.fire();
  }

  finding(id: number) {
    return this.review?.findings.find((f) => f.id === id);
  }

  dispose(): void {
    this.changed.dispose();
  }
}
