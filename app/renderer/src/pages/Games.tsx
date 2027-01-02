import { useCallback, useEffect, useState } from "react";
import { api, GENERAL_GAME, type Game, type GameDraft, type Term, type TermDraft } from "../api";
import type { PageProps } from "../App";
import { Memory } from "./Memory";
import { toProblem, useText } from "../strings";
import { Advanced, Choice, ConfirmButton, ConfirmDialog, Field, Problem, type ProblemInfo, STYLES } from "../ui";

const NEW_GAME: GameDraft = { name: "", style: "novel", notes: "", tag_patterns: [] };
const NEW_TERM: TermDraft = { source: "", target: "", kind: "character", gender: "", notes: "" };

export function GlossaryPage(props: PageProps) {
  const { t } = useText();
  const [tab, setTab] = useState<"terms" | "saved">("terms");
  return (
    <>
      <h1>{t("nav_games")}</h1>
      <div className="switch">
        {(["terms", "saved"] as const).map((name) => (
          <button key={name} type="button" aria-pressed={tab === name} onClick={() => setTab(name)}>
            {t(`tab_${name}`)}
          </button>
        ))}
      </div>
      {tab === "terms" ? <Games {...props} /> : <Memory {...props} />}
    </>
  );
}

function Games({ games, reloadGames }: PageProps) {
  const { t, n } = useText();
  const [selected, setSelected] = useState<number | "new">(games.at(-1)?.id ?? GENERAL_GAME);
  const game = games.find((g) => g.id === selected);
  const form = (
    <GameForm
      key={selected}
      game={game}
      onSaved={async (saved) => {
        await reloadGames();
        setSelected(saved.id);
      }}
      onDeleted={async () => {
        setSelected(GENERAL_GAME);
        await reloadGames();
      }}
    />
  );

  return (
    <>
      <div className="tabs">
        {games.map((g) => (
          <button
            key={g.id}
            type="button"
            aria-pressed={g.id === selected}
            onClick={() => setSelected(g.id)}
          >
            <bdi>{g.id === GENERAL_GAME ? t("general_game") : g.name}</bdi>
            {Boolean(g.terms) && <small>{n(g.terms!)}</small>}
          </button>
        ))}
        <button type="button" aria-pressed={selected === "new"} onClick={() => setSelected("new")}>
          + {t("add_game")}
        </button>
      </div>
      {game && <Glossary key={`glossary-${game.id}`} gameId={game.id} onChanged={reloadGames} />}
      {game ? <Advanced key={`about-${game.id}`} label={t("about_game")}>{form}</Advanced> : <div className="card">{form}</div>}
    </>
  );
}

function GameForm(props: {
  game?: Game;
  onSaved: (game: Game) => Promise<void>;
  onDeleted: () => Promise<void>;
}) {
  const { t } = useText();
  const { game } = props;
  const [draft, setDraft] = useState<GameDraft>(game ?? NEW_GAME);
  const [patterns, setPatterns] = useState(draft.tag_patterns.join("\n"));
  const [saved, setSaved] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [translations, setTranslations] = useState(false); // delete them too
  const [problem, setProblem] = useState<ProblemInfo | null>(null);

  function change(values: Partial<GameDraft>) {
    setDraft({ ...draft, ...values });
    setSaved(false);
  }

  async function attempt(action: () => Promise<void>) {
    setProblem(null);
    try {
      await action();
    } catch (error) {
      setProblem(toProblem(error));
    }
  }

  const save = () =>
    attempt(async () => {
      const { name, style, notes } = draft;
      const body = { name, style, notes, tag_patterns: patterns.split("\n").filter((p) => p.trim()) };
      const result = game
        ? await api<Game>("PUT", `/games/${game.id}`, body)
        : await api<Game>("POST", "/games", body);
      setSaved(true);
      await props.onSaved(result);
    });

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      {game?.id !== GENERAL_GAME && (
        <Field label={t("game_name")}>
          {(id) => (
            <input
              id={id}
              dir="auto"
              required
              maxLength={200}
              placeholder={t("new_game")}
              value={draft.name}
              onChange={(e) => change({ name: e.target.value })}
            />
          )}
        </Field>
      )}
      <Choice
        label={t("style")}
        value={draft.style}
        onChange={(style) => change({ style })}
        options={STYLES.map((s) => ({ value: s, label: t(`style_${s}`), hint: t(`style_${s}_hint`) }))}
      />
      <Field label={t("about_game")} hint={t("game_notes_hint")}>
        {(id) => (
          <textarea
            id={id}
            dir="auto"
            rows={3}
            maxLength={8000}
            value={draft.notes}
            onChange={(e) => change({ notes: e.target.value })}
          />
        )}
      </Field>
      <details>
        <summary>{t("tag_patterns")}</summary>
        <Field label={t("tag_patterns")} hint={t("tag_patterns_hint")}>
          {(id) => (
            <textarea
              id={id}
              dir="ltr"
              rows={2}
              spellCheck={false}
              placeholder={"@\\w+@"}
              value={patterns}
              onChange={(e) => {
                setPatterns(e.target.value);
                setSaved(false);
              }}
            />
          )}
        </Field>
      </details>
      <Problem value={problem} />
      <div className="actions">
        <button className="primary">{saved ? t("saved") : t("save")}</button>
        {game && game.id !== GENERAL_GAME && (
          <button type="button" className="quiet" onClick={() => setDeleting(true)}>{t("delete_game")}</button>
        )}
      </div>
      {deleting && game && (
        <ConfirmDialog
          title={t("delete_game_title", { name: game.name })}
          action={t("delete")}
          onConfirm={() =>
            void attempt(async () => {
              await api("DELETE", `/games/${game.id}?keep_translations=${!translations}`);
              await props.onDeleted();
            })
          }
          onClose={() => setDeleting(false)}
        >
          <p>{t("delete_game_text")}</p>
          <label className="check">
            <input type="checkbox" checked={translations} onChange={(e) => setTranslations(e.target.checked)} />
            {t("delete_game_translations")}
          </label>
          <small>{t("delete_game_kept")}</small>
        </ConfirmDialog>
      )}
    </form>
  );
}

function Glossary({ gameId, onChanged }: { gameId: number; onChanged: () => Promise<void> }) {
  const { t } = useText();
  const [terms, setTerms] = useState<Term[] | null>(null);
  const [editing, setEditing] = useState<Term | null>(null);
  const [problem, setProblem] = useState<ProblemInfo | null>(null);

  const load = useCallback(async () => {
    try {
      setTerms(await api<Term[]>("GET", `/games/${gameId}/glossary`));
    } catch (error) {
      setProblem(toProblem(error));
    }
  }, [gameId]);
  useEffect(() => void load(), [load]);

  async function changed() {
    setEditing(null);
    await load();
    await onChanged();
  }

  return (
    <section>
      <TermForm key={editing?.id ?? "new"} gameId={gameId} term={editing} onSaved={changed} onCancel={() => setEditing(null)} />
      <Problem value={problem} />
      {terms?.length === 0 && <p className="empty">{t("glossary_empty")}</p>}
      {terms && terms.length > 0 && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>{t("term_source")}</th>
                <th>{t("term_target")}</th>
                <th>{t("term_kind")}</th>
                <th>{t("term_gender")}</th>
                <th>{t("term_notes")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {terms.map((term) => (
                <tr key={term.id}>
                  <td><bdi>{term.source}</bdi></td>
                  <td><bdi lang="ar">{term.target}</bdi></td>
                  <td>{t(`kind_${term.kind}`)}</td>
                  <td>{term.gender && t(`gender_${term.gender}`)}</td>
                  <td dir="auto">{term.notes}</td>
                  <td className="tools">
                    <button type="button" className="quiet" onClick={() => setEditing(term)}>
                      {t("edit")}
                    </button>
                    <ConfirmButton
                      label={t("delete")}
                      onConfirm={async () => {
                        try {
                          await api("DELETE", `/games/${gameId}/glossary/${term.id}`);
                          await changed();
                        } catch (error) {
                          setProblem(toProblem(error));
                        }
                      }}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function TermForm(props: {
  gameId: number;
  term: Term | null;
  onSaved: () => Promise<void>;
  onCancel: () => void;
}) {
  const { t } = useText();
  const { term } = props;
  const [draft, setDraft] = useState<TermDraft>(term ?? NEW_TERM);
  const [problem, setProblem] = useState<ProblemInfo | null>(null);
  const change = (values: Partial<TermDraft>) => setDraft({ ...draft, ...values });

  async function save() {
    setProblem(null);
    const path = `/games/${props.gameId}/glossary`;
    try {
      if (term) await api("PUT", `${path}/${term.id}`, draft);
      else await api("POST", path, draft);
      setDraft({ ...NEW_TERM, kind: draft.kind }); // ready for the next one
      await props.onSaved();
    } catch (error) {
      setProblem(toProblem(error));
    }
  }

  return (
    <form
      className="card"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <div className="row">
        <Field label={t("term_source")}>
          {(id) => (
            <input id={id} dir="auto" required maxLength={200} value={draft.source}
              onChange={(e) => change({ source: e.target.value })} />
          )}
        </Field>
        <Field label={t("term_target")}>
          {(id) => (
            <input id={id} dir="rtl" lang="ar" required maxLength={200} value={draft.target}
              onChange={(e) => change({ target: e.target.value })} />
          )}
        </Field>
        <Field label={t("term_kind")}>
          {(id) => (
            <select id={id} value={draft.kind}
              onChange={(e) => change({ kind: e.target.value as TermDraft["kind"] })}>
              {(["character", "place", "item", "term"] as const).map((k) => (
                <option key={k} value={k}>{t(`kind_${k}`)}</option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("term_gender")}>
          {(id) => (
            <select id={id} value={draft.gender}
              onChange={(e) => change({ gender: e.target.value as TermDraft["gender"] })}>
              {(["", "male", "female"] as const).map((g) => (
                <option key={g} value={g}>{t(`gender_${g}`)}</option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("term_notes")}>
          {(id) => (
            <input id={id} dir="auto" maxLength={1000} value={draft.notes}
              onChange={(e) => change({ notes: e.target.value })} />
          )}
        </Field>
      </div>
      <Problem value={problem} />
      <div className="actions">
        <button className="primary">{term ? t("save") : t("add_term")}</button>
        {term && <button type="button" className="quiet" onClick={props.onCancel}>{t("cancel")}</button>}
      </div>
    </form>
  );
}
