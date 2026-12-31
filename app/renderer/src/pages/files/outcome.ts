import type { ProblemInfo } from "../../ui";
import type { Job } from "./types";

type Counts = Pick<Job, "status" | "total" | "done" | "errors">;

/** What the banner over a batch says. Only a finished batch without a single failure is good news. */
export function outcomeOf(job: Counts) {
  const partial = job.status === "finished" && job.errors > 0;
  return {
    text: partial ? ("files_job_partial" as const) : (`files_job_${job.status}` as const),
    tone: job.errors > 0 || job.status !== "finished" ? ("warning" as const) : ("good" as const),
    failed: job.errors,
  };
}

/** False once some of the failed strings were fixed by hand, when the banner's counts are history. */
export function isCurrent(job: Counts, failedNow: number): boolean {
  return failedNow >= job.errors;
}

/** The label of the button that translates everything still waiting, failed strings included. */
export function startLabel(waiting: number, failed: number) {
  if (failed === 0) return "files_translate" as const;
  return waiting > failed ? ("files_translate_rest" as const) : ("files_retry_failed" as const);
}

/** The service explains tag problems in English, such as "missing <b>, </b>; unexpected {1}". */
export function reasonOf(error: ProblemInfo, words: { missing: string; unexpected: string }): ProblemInfo {
  if (error.code !== "tags" || !error.message) return error;
  const message = error.message
    .replace(/\r?\n/g, "↵")
    // Isolated, or Arabic around the tags would turn "</b>" into "<b/>".
    .replace(/^missing (.*?)(?=; unexpected |$)/, (_, tags: string) => `${words.missing} \u2066${tags}\u2069`)
    .replace(/(^|; )unexpected (.*)$/, (_, before: string, tags: string) => `${before}${words.unexpected} \u2066${tags}\u2069`);
  return { ...error, message };
}
