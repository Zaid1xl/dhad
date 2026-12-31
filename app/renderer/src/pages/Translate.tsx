import { useState } from "react";
import { api, GENERAL_GAME, isReady, type LineResult, type MemoryRow, type Style } from "../api";
import type { PageProps } from "../App";
import { toProblem, useText } from "../strings";
import { Advanced, Field, GameSelect, PageHead, Problem, type ProblemInfo, STYLES, Tagged } from "../ui";
import { TargetEditor } from "./TargetEditor";

type Row = LineResult & { source: string };

export function TranslatePage({ settings, games, openSettings }: PageProps) {
  const { t } = useText();
  const [chosenGame, setGame] = useState(GENERAL_GAME);
  const [styleOverride, setStyle] = useState<Style | null>(null);
  const [text, setText] = useState("");
  const [speaker, setSpeaker] = useState("");
  const [force, setForce] = useState(false);
  const [rows, setRows] = useState<Row[]>([]);
  const [editing, setEditing] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<ProblemInfo | null>(null);

  const game = games.find((g) => g.id === chosenGame) ?? games[0]; // the chosen one may be deleted
  const style = styleOverride ?? game.style;
  const ready = isReady(settings);
  const sources = text.split("\n").map((line) => line.trim()).filter(Boolean);

  async function run() {
    setBusy(true);
    setProblem(null);
    setEditing(null);
    try {
      const results = await api<LineResult[]>("POST", "/translate", {
        game_id: game.id,
        style,
        force,
        lines: sources.map((line) => ({ text: line, speaker: speaker.trim() })),
      });
      setRows(results.map((result, i) => ({ ...result, source: sources[i] })));
    } catch (error) {
      setProblem(toProblem(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHead title={t("nav_translate")} settings={settings} onOpen={openSettings} />
      {!ready && (
        <p className="notice">
          {t("setup_needed")}
          <button type="button" onClick={openSettings}>{t("open_settings")}</button>
        </p>
      )}
      <form
        className="card"
        onSubmit={(e) => {
          e.preventDefault();
          void run();
        }}
      >
        <Field label={t("source_label")}>
          {(id) => (
            <textarea
              id={id}
              dir="ltr"
              rows={6}
              spellCheck={false}
              placeholder={"Press [Button_A] to open the <color=#ffd166>Vault</color>\nYou found {0} gold!"}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
          )}
        </Field>
        <div className="actions">
          <button className="primary big" disabled={!ready || busy || sources.length === 0}>
            {busy ? t("translating") : t("translate")}
          </button>
        </div>
        <Advanced label={t("quick_options")}>
          <div className="row">
            <Field label={t("game")}>
              {(id) => (
                <GameSelect
                  id={id}
                  games={games}
                  value={game.id}
                  onChange={(value) => {
                    setGame(value ?? GENERAL_GAME);
                    setStyle(null);
                  }}
                />
              )}
            </Field>
            <Field label={t("style")}>
              {(id) => (
                <select id={id} value={style} onChange={(e) => setStyle(e.target.value as Style)}>
                  {STYLES.map((s) => <option key={s} value={s}>{t(`style_${s}`)}</option>)}
                </select>
              )}
            </Field>
            <Field label={t("speaker")}>
              {(id) => (
                <input
                  id={id}
                  dir="auto"
                  maxLength={200}
                  placeholder={t("speaker_hint")}
                  value={speaker}
                  onChange={(e) => setSpeaker(e.target.value)}
                />
              )}
            </Field>
          </div>
          <label className="check">
            <input type="checkbox" checked={force} onChange={(e) => setForce(e.target.checked)} />
            {t("force")}
          </label>
        </Advanced>
      </form>
      <Problem value={problem} />

      {rows.length === 0 ? (
        <div className="empty">
          <p>{t("results_empty")}</p>
        </div>
      ) : (
        <ol className="pairs" aria-busy={busy}>
          {rows.map((row, i) => (
            <li key={i}>
              <p className="source" dir="ltr" lang="en"><Tagged text={row.source} tags={row.tags} /></p>
              <div className="target">
                {editing === i && row.id !== null ? (
                  <TargetEditor
                    id={row.id}
                    target={row.text}
                    onCancel={() => setEditing(null)}
                    onSaved={(saved: MemoryRow) => {
                      // The same line can appear more than once.
                      setRows(rows.map((r) => (r.id === saved.id ? { ...r, text: saved.target } : r)));
                      setEditing(null);
                    }}
                  />
                ) : (
                  <>
                    {row.error ? (
                      <Problem value={row.error} />
                    ) : (
                      <p dir="rtl" lang="ar"><Tagged text={row.text} tags={row.tags} /></p>
                    )}
                    <div className="meta">
                      <span className={`status ${row.status}`}>{t(`status_${row.status}`)}</span>
                      {row.missed_terms.length > 0 && (
                        <span>
                          {t("missed_terms")} <bdi>{row.missed_terms.join(", ")}</bdi>
                        </span>
                      )}
                      {row.id !== null && (
                        <button type="button" className="quiet" onClick={() => setEditing(i)}>
                          {t("edit")}
                        </button>
                      )}
                    </div>
                  </>
                )}
              </div>
            </li>
          ))}
        </ol>
      )}
    </>
  );
}
