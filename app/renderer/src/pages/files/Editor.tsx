import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api";
import { toProblem, useText } from "../../strings";
import { Advanced, Field, FilePath, Problem, type ProblemInfo, Tagged } from "../../ui";
import { reasonOf } from "./outcome";
import { toTop } from "./review";
import type { GameFile, GameString, TabProps } from "./types";

const PAGE_SIZE = 50;
const FILTERS = ["all", "todo", "done", "edited", "error", "excluded"] as const;

/** Original and Arabic side by side. `version` changes while a batch fills the file in. */
export function Editor(props: {
  file: GameFile;
  act: TabProps["act"];
  version: number;
  onClose: () => void;
}) {
  const { t, n } = useText();
  const { file, act } = props;
  const [query, setQuery] = useState("");
  const [only, setOnly] = useState<(typeof FILTERS)[number]>("all");
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<{ total: number; failed: number; rows: GameString[] } | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const [working, setWorking] = useState<number | null>(null);
  const [problem, setProblem] = useState<ProblemInfo | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const columns = `${file.options.source} ${file.options.target}`;

  const load = useCallback(async () => {
    const search = new URLSearchParams({ only, q: query, limit: String(PAGE_SIZE), offset: String(offset) });
    try {
      setPage(await api("GET", `/files/${file.id}/strings?${search}`));
      setProblem(null);
    } catch (error) {
      setProblem(toProblem(error));
    }
  }, [file.id, only, query, offset]);
  useEffect(() => {
    const timer = setTimeout(() => void load(), query ? 250 : 0); // not on every key while typing
    return () => clearTimeout(timer);
  }, [load, query, props.version, columns]);

  function turn(to: number) {
    setOffset(to);
    toTop(root.current);
  }
  function show(filter: typeof only) {
    setOnly(filter);
    setOffset(0);
  }

  async function change(row: GameString, action: () => Promise<unknown>) {
    setWorking(row.id);
    try {
      await action();
      await load();
    } catch (error) {
      setProblem(toProblem(error));
    } finally {
      setWorking(null);
    }
  }

  return (
    <div className="editor" ref={root}>
      <div className="actions">
        <button type="button" onClick={() => void act(async () => props.onClose())}>{t("files_back")}</button>
        <strong><FilePath path={file.path} /></strong>
      </div>
      <div className="row">
        <Field label={t("files_search")}>
          {(id) => (
            <input
              id={id}
              type="search"
              dir="auto"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setOffset(0);
              }}
            />
          )}
        </Field>
        <Field label={t("filter")}>
          {(id) => (
            <select
              id={id}
              value={only}
              onChange={(e) => show(e.target.value as typeof only)}
            >
              {FILTERS.map((f) => <option key={f} value={f}>{t(`filter_${f}`)}</option>)}
            </select>
          )}
        </Field>
      </div>
      {page && (page.failed > 0 || only === "error") && (
        <div className="actions">
          <button
            type="button"
            className="failed-only"
            aria-pressed={only === "error"}
            onClick={() => show(only === "error" ? "all" : "error")}
          >
            {t("failed_only", { count: n(page.failed) })}
          </button>
        </div>
      )}
      {file.options.columns && (
        <Advanced label={t("columns")}>
          <Columns file={file} act={act} />
        </Advanced>
      )}
      <Problem value={problem} />
      {page?.total === 0 && <p className="empty">{t("filter_none")}</p>}
      <ol className="pairs">
        {page?.rows.map((row) => (
          <li key={row.id} className={row.status} aria-busy={working === row.id}>
            <div>
              <p className="source" dir="ltr" lang="en"><Tagged text={row.source} tags={row.tags} /></p>
              <div className="meta">
                <bdi>{row.key}</bdi>
                {row.speaker && row.speaker !== row.source && <bdi>{row.speaker}</bdi>}
              </div>
            </div>
            <div className="target">
              {editing === row.id ? (
                <StringEditor row={row} onDone={() => { setEditing(null); void load(); }} onCancel={() => setEditing(null)} />
              ) : (
                <>
                  {row.error ? (
                    <Problem value={reasonOf(row.error, { missing: t("reason_missing"), unexpected: t("reason_unexpected") })} />
                  ) : (
                    <p dir="rtl" lang="ar"><Tagged text={row.target} tags={row.tags} /></p>
                  )}
                  <div className="meta">
                    <span className={`status ${row.status}`}>{t(`string_${row.status}`)}</span>
                    {row.status === "excluded" ? (
                      <button
                        type="button"
                        className="quiet"
                        disabled={working !== null}
                        onClick={() => void change(row, () => api("PATCH", `/files/strings/${row.id}`, { included: true }))}
                      >
                        {t("string_include")}
                      </button>
                    ) : (
                      <>
                        <button type="button" className="quiet" onClick={() => setEditing(row.id)}>{t("edit")}</button>
                        <button
                          type="button"
                          className="quiet"
                          disabled={working !== null}
                          onClick={() => void change(row, () => api("POST", `/files/strings/${row.id}/translate`))}
                        >
                          {t(working === row.id ? "translating" : row.target ? "string_again" : "translate")}
                        </button>
                        <button
                          type="button"
                          className="quiet"
                          disabled={working !== null}
                          onClick={() => void change(row, () => api("PATCH", `/files/strings/${row.id}`, { included: false }))}
                        >
                          {t("string_exclude")}
                        </button>
                      </>
                    )}
                  </div>
                </>
              )}
            </div>
          </li>
        ))}
      </ol>
      {page && page.total > PAGE_SIZE && (
        <div className="actions">
          <button type="button" disabled={offset === 0} onClick={() => turn(offset - PAGE_SIZE)}>{t("previous")}</button>
          <bdi>{n(offset + 1)}–{n(Math.min(offset + PAGE_SIZE, page.total))} / {n(page.total)}</bdi>
          <button type="button" disabled={offset + PAGE_SIZE >= page.total} onClick={() => turn(offset + PAGE_SIZE)}>{t("next")}</button>
        </div>
      )}
    </div>
  );
}

function StringEditor(props: { row: GameString; onDone: () => void; onCancel: () => void }) {
  const { t } = useText();
  const [value, setValue] = useState(props.row.target);
  const [problem, setProblem] = useState<ProblemInfo | null>(null);

  async function save() {
    try {
      await api("PATCH", `/files/strings/${props.row.id}`, { target: value });
      props.onDone();
    } catch (error) {
      setProblem(toProblem(error));
    }
  }
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") props.onCancel();
        if (e.key === "Enter" && e.ctrlKey) void save();
      }}
    >
      <textarea
        dir="rtl"
        lang="ar"
        rows={3}
        autoFocus
        aria-label={t("term_target")}
        value={value}
        onChange={(e) => setValue(e.target.value)}
      />
      <Problem value={problem} />
      <div className="actions">
        <button className="primary">{t("save")}</button>
        <button type="button" className="quiet" onClick={props.onCancel}>{t("cancel")}</button>
        <small>{t("save_hint")}</small>
      </div>
    </form>
  );
}

function Columns({ file, act }: { file: GameFile; act: TabProps["act"] }) {
  const { t } = useText();
  const { columns = [], source = 0, target = 0 } = file.options;
  const select = (label: string, value: number, other: (value: number) => object, hint?: string) => (
    <Field label={label} hint={hint}>
      {(id) => (
        <select
          id={id}
          value={value}
          onChange={(e) =>
            void act(async () => void (await api("PUT", `/files/${file.id}/columns`, other(Number(e.target.value)))))
          }
        >
          {columns.map((name, i) => <option key={i} value={i}>{name || i + 1}</option>)}
        </select>
      )}
    </Field>
  );
  return (
    <div className="row">
      {select(t("column_source"), source, (value) => ({ source: value, target: target === source ? value : target }))}
      {select(t("column_target"), target, (value) => ({ source, target: value }), t("column_target_hint"))}
    </div>
  );
}
