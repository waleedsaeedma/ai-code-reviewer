// One review, from the price to the findings:
//   price + Start → POST start → poll every second (progress bar, Cancel) → findings → red lines.

import * as vscode from "vscode";
import type { ApiClient } from "./api";
import type { FindingDiagnostics } from "./diagnostics";
import { isKeyProblem, progress, statusBarText, summaryText } from "./findings";
import type { Finding, PrepareResult, ReviewStatus } from "./types";

/** The review you are working on now (the sidebar, lightbulb and chat use it in steps 8-9). */
export interface ActiveReview {
  id: string;
  client: ApiClient;
  findings: Finding[];
}

export interface ReviewUi {
  diagnostics: FindingDiagnostics;
  statusBar: vscode.StatusBarItem;
  log: (line: string) => void;
  onFindings: (review: ActiveReview | undefined) => void;    // steps 8-9 listen here
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** Show the price and ask. Offers to create PROJECT_CONTEXT.md when it is missing. */
async function confirm(client: ApiClient, project: string, prep: PrepareResult): Promise<boolean> {
  const price = `${prep.files.length} file(s) · ${prep.tasks} agent tasks · about $${prep.dollars.toFixed(2)}`;
  const buttons = prep.has_context ? ["Start review"] : ["Start review", "Create PROJECT_CONTEXT.md first"];
  const extra = prep.has_context ? "" : "\n\nThis project has no ai_review/PROJECT_CONTEXT.md, so the "
    + "reviewer does not know your rules yet.";
  const choice = await vscode.window.showInformationMessage(
    `Review ${price}?${extra}`, { modal: true }, ...buttons);
  if (choice === "Create PROJECT_CONTEXT.md first") {
    const { path } = await client.createContext(project);
    await vscode.window.showTextDocument(vscode.Uri.file(path));
    vscode.window.showInformationMessage("Write your project's rules in this file, save it, then start the review again.");
    return false;
  }
  return choice === "Start review";
}

/** Start the review and follow it with a progress bar until it waits for you (or stops). */
async function follow(client: ApiClient, id: string, total: number): Promise<ReviewStatus> {
  await client.start(id);
  return vscode.window.withProgress(
    { location: vscode.ProgressLocation.Notification, title: "Reviewing", cancellable: true },
    async (bar, cancel) => {
      let shown = 0;
      cancel.onCancellationRequested(() => {
        bar.report({ message: "Stopping…" });
        client.cancel(id).catch(() => undefined);           // already finished → nothing to cancel
      });
      bar.report({ message: `0 / ${total} agent tasks` });
      while (true) {
        await sleep(1000);
        const status = await client.status(id);
        if (status.status !== "running") return status;
        if (!cancel.isCancellationRequested) {
          const step = progress(status);
          bar.report({ message: step.text, increment: step.percent - shown });
          shown = step.percent;
        }
      }
    });
}

export async function runReview(client: ApiClient, project: string, prep: PrepareResult, ui: ReviewUi,
                                options: { confirm?: boolean } = {}): Promise<ActiveReview | undefined> {
  if (options.confirm !== false && !(await confirm(client, project, prep))) return undefined;

  ui.diagnostics.clear();                                   // a new review replaces the old marks
  ui.onFindings(undefined);
  const status = await follow(client, prep.review_id, prep.tasks);

  if (status.status === "cancelled") {
    vscode.window.showInformationMessage("Review cancelled. Nothing was saved.");
    return undefined;
  }
  if (status.status === "failed") {
    ui.log(`review failed: ${status.error}`);
    const keyProblem = isKeyProblem(status.error);
    // NOT awaited: a message's promise only ends when the user clicks or closes it
    vscode.window.showErrorMessage(
      keyProblem ? "OpenAI refused the API key." : `The review failed: ${status.error}`,
      ...(keyProblem ? ["Change API key"] : ["Show log"]),
    ).then((choice) => {
      if (choice === "Change API key") vscode.commands.executeCommand("aiReview.changeApiKey");
      if (choice === "Show log") vscode.commands.executeCommand("aiReview.showLog");
    });
    return undefined;
  }

  const findings = status.findings ?? [];
  const review: ActiveReview = { id: prep.review_id, client, findings };
  ui.diagnostics.show(findings);
  ui.statusBar.text = statusBarText(findings);
  ui.statusBar.show();
  ui.onFindings(review);

  for (const error of status.errors ?? []) ui.log(`agent problem: ${error}`);
  const warning = status.errors?.length ? ` (${status.errors.length} file(s) could not be fully reviewed — see the log)` : "";
  // NOT awaited (see above): the review is done now, the message may stay open as long as it likes
  vscode.window.showInformationMessage(summaryText(findings) + warning, ...(findings.length ? ["Show Problems"] : []))
    .then((choice) => {
      if (choice === "Show Problems") vscode.commands.executeCommand("workbench.actions.view.problems");
    });
  return review;
}
