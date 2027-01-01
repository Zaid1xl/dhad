/** Looks for a new version now and then, and says so once. It never reports a failure: the user did
 * not ask, so being offline is none of their concern. */
import type { UpdateCheck, UpdateNotice } from "../shared";

export const FIRST_CHECK_MS = 4_500; // after the start, which stays quick
export const NEXT_CHECK_MS = 6 * 60 * 60 * 1000;

export class UpdateWatch {
  private notice: UpdateNotice | null = null;
  private timer?: ReturnType<typeof setTimeout>;
  private dismissed = false;

  private readonly check: () => Promise<UpdateCheck>;
  private readonly enabled: () => Promise<boolean>;
  private readonly tell: (notice: UpdateNotice) => void;

  /** enabled: the user's setting, asked before every check. */
  constructor(
    check: () => Promise<UpdateCheck>,
    enabled: () => Promise<boolean>,
    tell: (notice: UpdateNotice) => void,
  ) {
    this.check = check;
    this.enabled = enabled;
    this.tell = tell;
  }

  start(delay = FIRST_CHECK_MS): void {
    this.stop();
    this.timer = setTimeout(() => void this.look().finally(() => this.start(NEXT_CHECK_MS)), delay);
  }

  stop(): void {
    clearTimeout(this.timer);
  }

  async look(): Promise<void> {
    try {
      if (await this.enabled()) this.found(await this.check());
    } catch {
      // Silent on purpose.
    }
  }

  /** Also called with the result of a check the user asked for. */
  found(check: UpdateCheck): void {
    if (check.status !== "available") return;
    if (this.notice?.release.version === check.release.version) return;
    this.set({ release: check.release, at: new Date().toISOString(), dismissed: this.dismissed });
  }

  /** "Later": no banner again until the app is started again. The dot on About stays. */
  later(): void {
    this.dismissed = true;
    if (this.notice) this.set({ ...this.notice, dismissed: true });
  }

  current(): UpdateNotice | null {
    return this.notice;
  }

  private set(notice: UpdateNotice): void {
    this.notice = notice;
    this.tell(notice);
  }
}
