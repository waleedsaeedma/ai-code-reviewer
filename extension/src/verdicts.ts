// Your ✅ / ❌ marks, kept in the extension until you press Submit (the server only gets them then).
// No "vscode" import → tested in plain Node.

export type Verdict = "genuine" | "not_bug";

export interface Mark {
  verdict: Verdict;
  reason?: string;           // only for "not a bug": why it is OK → an Accepted choice
}

export class Verdicts {
  private readonly marks = new Map<number, Mark>();

  set(id: number, verdict: Verdict, reason?: string): void {
    this.marks.set(id, { verdict, reason: reason?.trim() || undefined });
  }

  unset(id: number): void {
    this.marks.delete(id);
  }

  get(id: number): Mark | undefined {
    return this.marks.get(id);
  }

  /** How many of each, and how many of the findings are not marked yet. */
  tally(findingIds: number[]): { genuine: number; notBug: number; open: number } {
    let genuine = 0;
    let notBug = 0;
    for (const id of findingIds) {
      const mark = this.marks.get(id);
      if (mark?.verdict === "genuine") genuine += 1;
      if (mark?.verdict === "not_bug") notBug += 1;
    }
    return { genuine, notBug, open: findingIds.length - genuine - notBug };
  }

  /** Exactly the JSON /submit expects: {"verdicts": {"1": "genuine"}, "reasons": {"3": "..."}} */
  payload(): { verdicts: Record<string, Verdict>; reasons: Record<string, string> } {
    const verdicts: Record<string, Verdict> = {};
    const reasons: Record<string, string> = {};
    for (const [id, mark] of this.marks) {
      verdicts[String(id)] = mark.verdict;
      if (mark.verdict === "not_bug" && mark.reason) reasons[String(id)] = mark.reason;
    }
    return { verdicts, reasons };
  }
}

/** "✅ ", "❌ " or "" — shown in front of a finding in the sidebar and the hover. */
export function markPrefix(mark: Mark | undefined): string {
  if (!mark) return "";
  return mark.verdict === "genuine" ? "✅ " : "❌ ";
}
