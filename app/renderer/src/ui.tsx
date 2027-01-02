import { Cpu } from "lucide-react";
import { Fragment, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { GENERAL_GAME, type Game, isReady, type Settings } from "./api";
import type { ProblemInfo } from "../../shared";
import { pathParts } from "./pages/files/review";
import { useText } from "./strings";

export type { ProblemInfo };

export function Problem({ value }: { value: ProblemInfo | null }) {
  const { problem } = useText();
  if (!value) return null;
  return (
    <p className="problem" role="alert">
      {problem(value.code)}
      {value.message && value.message !== value.code && (
        <small dir="auto">{value.message}</small>
      )}
    </p>
  );
}

/** Everything a first-time user can ignore. */
export function Advanced({ label, children }: { label?: string; children: ReactNode }) {
  const { t } = useText();
  return (
    <details className="advanced">
      <summary>{label ?? t("advanced")}</summary>
      <div>{children}</div>
    </details>
  );
}

/** Page title with two badges beside it, state and engine. They lead to the engine settings. */
export function PageHead(props: {
  title: string;
  settings: Settings;
  activity?: "running" | "live_paused" | "translating_now";
  onOpen: () => void;
}) {
  const { t } = useText();
  const ready = isReady(props.settings);
  const status = !ready ? "needs_setup" : (props.activity ?? "ready");
  return (
    <header className="head">
      <h1><bdi>{props.title}</bdi></h1>
      <button type="button" className="badges" onClick={props.onOpen}>
        <span role="status" className={`state ${status}`}>{t(status)}</span>
        <span title={t("engine_in_use")}>
          <Cpu size={16} aria-label={t("engine_in_use")} /> {t(`engine_${props.settings.provider}`)}
        </span>
      </button>
    </header>
  );
}

export function Field(props: {
  label: string;
  hint?: string;
  children: (id: string) => ReactNode;
}) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{props.label}</label>
      {props.children(id)}
      {props.hint && <small>{props.hint}</small>}
    </div>
  );
}

export function Choice<T extends string>(props: {
  label: string;
  value: T;
  options: { value: T; label: string; hint?: string }[];
  onChange: (value: T) => void;
}) {
  const name = useId();
  return (
    <fieldset className="choice">
      <legend>{props.label}</legend>
      <div>
        {props.options.map((option) => (
          <label key={option.value}>
            <input
              type="radio"
              name={name}
              checked={option.value === props.value}
              onChange={() => props.onChange(option.value)}
            />
            <span>
              {option.label}
              {option.hint && <small>{option.hint}</small>}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/** For steps that cannot be undone. Esc and "Cancel" close it, and "Cancel" has the focus. */
export function ConfirmDialog(props: {
  title: string;
  action: string;
  children: ReactNode;
  onConfirm: () => void;
  onClose: () => void;
}) {
  const { t } = useText();
  const title = useId();
  const box = useRef<HTMLDialogElement>(null);
  useEffect(() => box.current?.showModal(), []);
  return (
    <dialog ref={box} aria-labelledby={title} onClose={props.onClose}>
      <h2 id={title}>{props.title}</h2>
      {props.children}
      <div className="actions">
        <button type="button" autoFocus onClick={props.onClose}>{t("cancel")}</button>
        <button
          type="button"
          className="danger"
          onClick={() => {
            props.onConfirm();
            props.onClose();
          }}
        >
          {props.action}
        </button>
      </div>
    </dialog>
  );
}

/** Asks for a second click instead of opening a dialog. */
export function ConfirmButton(props: { label: string; onConfirm: () => void; disabled?: boolean }) {
  const { t } = useText();
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    if (!armed) return;
    const timer = setTimeout(() => setArmed(false), 4000);
    return () => clearTimeout(timer);
  }, [armed]);
  return (
    <button
      type="button"
      className={armed ? "danger" : "quiet"}
      disabled={props.disabled}
      onBlur={() => setArmed(false)}
      onClick={() => {
        if (armed) props.onConfirm();
        setArmed(!armed);
      }}
    >
      {armed ? t("confirm") : props.label}
    </button>
  );
}

/** A file's path, which wraps between folders. */
export function FilePath({ path }: { path: string }) {
  const { t } = useText();
  const { parts, archive } = pathParts(path);
  return (
    <>
      <span dir="ltr" className="path">{parts.map((part, i) => <Fragment key={i}>{part}<wbr /></Fragment>)}</span>
      {archive && <small className="archive">{t("in_archive")} <bdi dir="ltr">{archive}</bdi></small>}
    </>
  );
}

const VISIBLE: Record<string, string> = { "\n": "↵", "\r\n": "↵", "\t": "⇥" };

/** Game text with its locked variables and tags shown as chips. */
export function Tagged({ text, tags }: { text: string; tags: string[] }) {
  const parts: ReactNode[] = [];
  const left = [...tags];
  let plain = "";
  let at = 0;
  while (at < text.length) {
    const index = left.findIndex((tag) => text.startsWith(tag, at));
    if (index < 0) {
      plain += text[at++];
      continue;
    }
    const [tag] = left.splice(index, 1);
    parts.push(plain, <bdi key={at} className="tag" dir="ltr">{VISIBLE[tag] ?? tag}</bdi>);
    plain = "";
    at += tag.length;
  }
  return <>{parts}{plain}</>;
}

export function GameSelect(props: {
  id: string;
  games: Game[];
  value: number | null;
  onChange: (id: number | null) => void;
  all?: boolean;
}) {
  const { t } = useText();
  return (
    <select
      id={props.id}
      value={props.value ?? ""}
      onChange={(e) => props.onChange(e.target.value ? Number(e.target.value) : null)}
    >
      {props.all && <option value="">{t("all_games")}</option>}
      {props.games.map((game) => (
        <option key={game.id} value={game.id}>
          {game.id === GENERAL_GAME ? t("general_game") : game.name}
        </option>
      ))}
    </select>
  );
}

export const STYLES = ["novel", "modern", "colloquial"] as const;
