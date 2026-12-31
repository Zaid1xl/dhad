import { useCallback, useEffect, useState } from "react";
import { api, type MemoryRow, type Stats } from "../api";
import type { PageProps } from "../App";
import { toProblem, useText } from "../strings";
import { ConfirmButton, Field, GameSelect, Problem, type ProblemInfo, Tagged } from "../ui";
import { TargetEditor } from "./TargetEditor";

const PAGE_SIZE = 50;

/** Engines without a choice of model are shown by name. */
const MACHINE: Record<string, "engine_free" | "engine_offline"> = {
  free: "engine_free",
  "opus-mt-tc-big": "engine_offline",
};

export function Memory({ games }: PageProps) {
  const { t, n } = useText();
  const [game, setGame] = useState<number | null>(null);
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<{ total: number; rows: MemoryRow[] } | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const [problem, setProblem] = useState<ProblemInfo | null>(null);

  const load = useCallback(
    async (stale: () => boolean = () => false) => {
      const params = new URLSearchParams({ q: query, limit: String(PAGE_SIZE), offset: String(offset) });
      if (game !== null) params.set("game_id", String(game));
      try {
        const [nextPage, nextStats] = await Promise.all([
          api<{ total: number; rows: MemoryRow[] }>("GET", `/memory?${params}`),
          api<Stats>("GET", "/stats"),
        ]);
        if (stale()) return; // a newer search is already running
        setPage(nextPage);
        setStats(nextStats);
        setProblem(null);
      } catch (error) {
        if (!stale()) setProblem(toProblem(error));
      }
    },
    [game, query, offset],
  );
  useEffect(() => {
    let old = false;
    const timer = setTimeout(() => void load(() => old), 150);
    return () => {
      old = true;
      clearTimeout(timer);
    };
  }, [load]);

  async function remove(path: string) {
    try {
      await api("DELETE", path);
      if (offset === 0) await load();
      else setOffset(0);
    } catch (error) {
      setProblem(toProblem(error));
    }
  }

  return (
    <>
      {stats && (
        <dl className="stats">
          <div><dt>{t("stat_lines")}</dt><dd>{n(stats.lines)}</dd></div>
          <div><dt>{t("stat_hits")}</dt><dd>{n(stats.hits)}</dd></div>
          <div><dt>{t("stat_tokens")}</dt><dd>{n(stats.input_tokens + stats.output_tokens)}</dd></div>
          <div><dt>{t("stat_cost")}</dt><dd dir="ltr">${stats.cost_usd.toFixed(stats.cost_usd < 1 ? 4 : 2)}</dd></div>
        </dl>
      )}
      <div className="row">
        <Field label={t("search")}>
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
        <Field label={t("game")}>
          {(id) => (
            <GameSelect
              id={id}
              all
              games={games}
              value={game}
              onChange={(value) => {
                setGame(value);
                setOffset(0);
              }}
            />
          )}
        </Field>
      </div>
      <Problem value={problem} />
      {page?.total === 0 && (
        <p className="empty">{query || game !== null ? t("memory_none") : t("memory_empty")}</p>
      )}
      {page && page.total > 0 && (
        <>
          <ol className="pairs">
            {page.rows.map((row) => (
              <li key={row.id}>
                <p className="source" dir="ltr" lang="en"><Tagged text={row.source} tags={row.tags} /></p>
                <div className="target">
                  {editing === row.id ? (
                    <TargetEditor
                      id={row.id}
                      target={row.target}
                      onCancel={() => setEditing(null)}
                      onSaved={() => {
                        setEditing(null);
                        void load();
                      }}
                    />
                  ) : (
                    <>
                      <p dir="rtl" lang="ar"><Tagged text={row.target} tags={row.tags} /></p>
                      <div className="meta">
                        {row.edited ? (
                          <span className="status cached">{t("edited")}</span>
                        ) : (
                          <bdi>{MACHINE[row.model] ? t(MACHINE[row.model]) : row.model}</bdi>
                        )}
                        {row.speaker && <bdi>{row.speaker}</bdi>}
                        {row.hits > 0 && <span>{t("used")} {n(row.hits)}×</span>}
                        <button type="button" className="quiet" onClick={() => setEditing(row.id)}>
                          {t("edit")}
                        </button>
                        <ConfirmButton label={t("delete")} onConfirm={() => void remove(`/memory/${row.id}`)} />
                      </div>
                    </>
                  )}
                </div>
              </li>
            ))}
          </ol>
          <div className="actions">
            <button type="button" disabled={offset === 0} onClick={() => setOffset(offset - PAGE_SIZE)}>
              {t("previous")}
            </button>
            <button
              type="button"
              disabled={offset + PAGE_SIZE >= page.total}
              onClick={() => setOffset(offset + PAGE_SIZE)}
            >
              {t("next")}
            </button>
            <ConfirmButton
              label={t("clear_memory")}
              onConfirm={() => void remove(game === null ? "/memory" : `/memory?game_id=${game}`)}
            />
          </div>
        </>
      )}
    </>
  );
}
