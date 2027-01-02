import { useEffect, useState } from "react";
import { api, type Game, GENERAL_GAME, isReady, type Settings } from "../../api";
import { toProblem, useText } from "../../strings";
import { Advanced, ConfirmButton, ConfirmDialog, Field, FilePath, GameSelect, Problem, type ProblemInfo } from "../../ui";
import { Editor } from "./Editor";
import { isCurrent, outcomeOf, startLabel } from "./outcome";
import { allChosen, failedFirst, toggleAll } from "./review";
import type { Estimate, Found, Job, Notice, Scan, TabProps } from "./types";

type Props = TabProps & {
  settings: Settings;
  setSettings: (settings: Settings) => void;
  games: Game[];
  job: Job | null;
  onStarted: (job: Job | null) => void;
  openLive: () => void;
};

export function TextTab(props: Props) {
  const { t, n } = useText();
  const { project, act, busy, job } = props;
  const [open, setOpen] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);
  const [wiping, setWiping] = useState(false);
  const path = `/files/projects/${project.id}`;
  const running = job?.status === "running";
  const file = project.files.find((f) => f.id === open);
  const translated = project.files.reduce((sum, f) => sum + f.done, 0);

  if (file) {
    return <Editor key={file.id} {...{ file, act }} version={job ? job.done + job.errors : 0} onClose={() => setOpen(null)} />;
  }
  if (adding || project.files.length === 0) {
    return <AddFiles {...{ project, act, busy }} openLive={props.openLive} onDone={() => setAdding(false)} />;
  }
  return (
    <>
      {running ? <Progress job={job} /> : <Start {...props} />}

      <h2>{t("files_list")}</h2>
      <ul className="list">
        {failedFirst(project.files).map((f) => (
          <li key={f.id} className={f.errors > 0 ? "failed" : undefined}>
            <div>
              <strong><FilePath path={f.path} /></strong>
              <progress value={f.done} max={Math.max(f.strings, 1)} aria-label={f.path} />
              <small>
                {t("files_done", { done: n(f.done), total: n(f.strings) })}
                {f.errors > 0 && <span className="status error"> · {t("files_failed", { count: n(f.errors) })}</span>}
              </small>
              {f.state === "changed" && (
                <p className="problem">
                  {t("files_changed")}
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void act(async () => void (await api("POST", `${path}/accept`, { path: f.path })))}
                  >
                    {t("files_accept")}
                  </button>
                </p>
              )}
              {f.state === "missing" && <p className="problem">{t("error_file_missing")}</p>}
            </div>
            <div className="actions">
              <button type="button" onClick={() => setOpen(f.id)}>{t("files_review")}</button>
              <ConfirmButton
                label={t("remove")}
                disabled={busy || running}
                onConfirm={() => void act(async () => void (await api("DELETE", `/files/${f.id}`)))}
              />
            </div>
          </li>
        ))}
      </ul>
      <div className="actions">
        <button type="button" disabled={running} onClick={() => setAdding(true)}>{t("files_add")}</button>
        {translated > 0 && (
          <button type="button" className="quiet" disabled={busy || running} onClick={() => setWiping(true)}>
            {t("files_start_over")}
          </button>
        )}
      </div>
      {wiping && (
        <ConfirmDialog
          title={t("files_start_over_title", { name: project.name })}
          action={t("files_start_over_confirm")}
          onConfirm={() =>
            void act(async () => {
              await api("DELETE", `${path}/translations`);
              props.onStarted(null); // the result of the last batch is no longer true
            })
          }
          onClose={() => setWiping(false)}
        >
          <p>{t("files_start_over_text", { count: n(translated) })}</p>
          {project.installed.length > 0 && <p>{t("files_start_over_game")}</p>}
        </ConfirmDialog>
      )}

      <Advanced>
        <Field label={t("game")} hint={t("files_game_hint")}>
          {(id) => (
            <GameSelect
              id={id}
              games={props.games}
              value={project.game_id}
              onChange={(game_id) =>
                void act(async () => void (await api("PATCH", path, { game_id: game_id ?? GENERAL_GAME })))
              }
            />
          )}
        </Field>
      </Advanced>
    </>
  );
}

function AddFiles({ project, act, busy, openLive, onDone }: TabProps & { openLive: () => void; onDone: () => void }) {
  const { t, n } = useText();
  const [scan, setScan] = useState<Scan | null>(null);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [tries, setTries] = useState(0);
  const [problem, setProblem] = useState<ProblemInfo | null>(null);
  const path = `/files/projects/${project.id}`;

  useEffect(() => {
    let left = false;
    setScan(null);
    setProblem(null);
    api<Scan>("GET", `${path}/scan`).then(
      (result) => {
        if (left) return;
        setScan(result);
        setChosen(new Set(result.files.filter((f) => f.suggested).map((f) => f.path)));
      },
      (error) => left || setProblem(toProblem(error)),
    );
    return () => {
      left = true;
    };
  }, [path, project.has_key, tries]);

  function toggle(file: string) {
    const next = new Set(chosen);
    if (!next.delete(file)) next.add(file);
    setChosen(next);
  }
  const found = scan?.files ?? null;
  const likely = found?.filter((f) => f.suggested) ?? [];
  const others = found?.filter((f) => !f.suggested) ?? [];
  const all = (files: Found[]) => (
    <button type="button" className="quiet" onClick={() => setChosen(toggleAll(chosen, files))}>
      {t(allChosen(chosen, files) ? "select_none" : "select_all")}
    </button>
  );
  const list = (files: Found[]) => (
    <ul className="list ticks">
      {files.map((f) => (
        <li key={f.path}>
          <label className="check">
            <input type="checkbox" checked={chosen.has(f.path)} onChange={() => toggle(f.path)} />
            <span><FilePath path={f.path} /></span>
          </label>
          <small>
            {t("files_strings", { count: n(f.strings) })}
            {f.other_language && ` · ${t("files_other_language")}`}
          </small>
        </li>
      ))}
    </ul>
  );

  return (
    <>
      <Problem value={problem} />
      {!found && !problem && <p className="empty" role="status">{t("files_scanning")}</p>}
      {scan?.notices.map((notice) => (
        <ScanNotice
          key={notice.code}
          {...{ notice, busy, openLive }}
          onKey={(aes_key) =>
            void act(async () => {
              await api("PATCH", path, { aes_key });
              setTries(tries + 1); // a second key is a change as well
            })
          }
        />
      ))}
      {found?.length === 0 && scan?.notices.length === 0 && (
        <div className="empty">
          <p>{t("files_none")}</p>
          <p>{t("files_none_hint")}</p>
        </div>
      )}
      {likely.length > 0 && (
        <>
          <div className="list-head">
            <p className="lead">{t("files_found")}</p>
            {all(likely)}
          </div>
          {list(likely)}
        </>
      )}
      {others.length > 0 && (
        <Advanced label={t("files_unlikely", { count: n(others.length) })}>
          <div className="list-head">{all(others)}</div>
          {list(others)}
        </Advanced>
      )}
      <div className="actions after">
        {found && found.length > 0 && (
          <button
            type="button"
            className="primary big"
            disabled={busy || chosen.size === 0}
            onClick={() =>
              void act(async () => {
                await api("POST", `${path}/files`, { paths: [...chosen] });
                onDone();
              })
            }
          >
            {t("files_add_chosen", { count: n(chosen.size) })}
          </button>
        )}
        {project.files.length > 0 && <button type="button" onClick={onDone}>{t("cancel")}</button>}
      </div>
    </>
  );
}

/** Says why a game's text is out of reach, and what to do instead. */
function ScanNotice(props: { notice: Notice; busy: boolean; openLive: () => void; onKey: (key: string) => void }) {
  const { t } = useText();
  const { notice } = props;
  const [key, setKey] = useState("");
  const locked = notice.code === "encrypted" || notice.code === "key";
  return (
    <section className={`notice stacked ${notice.code}`} role="status">
      <strong>{t(`scan_${notice.code}`)}</strong>
      <p>{t(`scan_${notice.code}_hint`)}</p>
      {notice.files.length > 0 && (
        <small>
          {notice.files.slice(0, 4).map((file) => <span key={file}><FilePath path={file} /></span>)}
          {notice.files.length > 4 && "…"}
        </small>
      )}
      {locked && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            props.onKey(key);
          }}
        >
          <Field label={t("aes_key")} hint={t("aes_key_hint")}>
            {(id) => (
              <input
                id={id}
                dir="ltr"
                spellCheck={false}
                autoComplete="off"
                maxLength={200}
                placeholder="0x…"
                value={key}
                onChange={(e) => setKey(e.target.value)}
              />
            )}
          </Field>
          <div className="actions">
            <button className="primary" disabled={props.busy || !key.trim()}>{t("aes_key_use")}</button>
          </div>
        </form>
      )}
      {(notice.code === "packed" || notice.code === "compressed" || locked) && (
        <div className="actions">
          <button type="button" className={notice.code === "packed" ? "primary" : "quiet"} onClick={props.openLive}>
            {t("open_live")}
          </button>
        </div>
      )}
    </section>
  );
}

function Progress({ job }: { job: Job }) {
  const { t, n } = useText();
  const minutes = job.seconds_left === null ? null : Math.ceil(job.seconds_left / 60);
  return (
    <section className="panel estimate">
      <label className="download">
        <span role="status">
          {t("files_progress", { done: n(job.done), total: n(job.total) })}
          {job.errors > 0 && <span className="status error"> · {t("files_job_errors", { count: n(job.errors) })}</span>}
        </span>
        <progress value={job.done + job.errors} max={Math.max(job.total, 1)} />
      </label>
      <div className="actions">
        <button type="button" className="big stop" onClick={() => void api("DELETE", "/files/job")}>
          {t("live_stop")}
        </button>
        {minutes !== null && job.done + job.errors > 0 && <small>{t("files_minutes", { count: n(minutes) })}</small>}
      </div>
    </section>
  );
}

function money(value: number): string {
  return value > 0 && value < 0.01 ? "<$0.01" : `$${value.toFixed(2)}`;
}

/** The estimate, and the button that starts the batch. */
function Start({ project, settings, setSettings, act, busy, job, onStarted }: Props) {
  const { t, n } = useText();
  const [estimate, setEstimate] = useState<Estimate | null>(null);
  const [problem, setProblem] = useState<ProblemInfo | null>(null);
  const path = `/files/projects/${project.id}`;
  const model = settings.models[settings.provider];
  const revision = `${project.game_id} ${project.files.map((f) => `${f.id}:${f.done}/${f.strings}/${f.errors}`)}`;

  useEffect(() => {
    let left = false;
    api<Estimate>("POST", `${path}/estimate`, {}).then(
      (value) => left || (setEstimate(value), setProblem(null)),
      (error) => left || setProblem(toProblem(error)),
    );
    return () => {
      left = true;
    };
  }, [path, revision, settings.provider, model, settings.effort, settings.prices]);

  const failed = project.files.reduce((sum, f) => sum + f.errors, 0);
  const outcome = job && outcomeOf(job);
  const ended = job && outcome && isCurrent(job, failed) && (
    <>
      <div role="status" className={`outcome ${outcome.tone}`}>
        {t(outcome.text, { done: n(job.done), total: n(job.total) })}
        {outcome.failed > 0 && <> · {t("files_job_errors", { count: n(outcome.failed) })}</>}
        {job.tokens > 0 && (
          <small>{t("files_spent", { tokens: n(job.tokens), cost: job.cost_usd === null ? "—" : money(job.cost_usd) })}</small>
        )}
        {outcome.failed > 0 && <small>{t("files_failed_hint")}</small>}
      </div>
      <Problem value={job.problem} />
    </>
  );
  if (!estimate) return <Problem value={problem} />;
  if (estimate.strings === 0) {
    return (
      <section className="panel estimate">
        {ended}
        <p>{t("files_all_done")}</p>
      </section>
    );
  }

  const [low, high] = estimate.cost_usd ?? [0, 0];
  const tokens = estimate.output_tokens.map((out) => out + estimate.input_tokens);
  const range = (from: string, to: string) => (from === to ? from : `${from} – ${to}`);
  return (
    <section className="panel estimate">
      {ended}
      <h2>{t("estimate")}</h2>
      <dl className="stats">
        <div><dt>{t("estimate_strings")}</dt><dd>{n(estimate.strings)}</dd></div>
        <div><dt>{t("estimate_words")}</dt><dd>{n(estimate.words)}</dd></div>
        <div>
          <dt>{t("estimate_saved")}</dt>
          <dd>{n(estimate.cached + estimate.repeated)}</dd>
        </div>
        <div>
          <dt>{t("estimate_cost")}</dt>
          <dd dir="ltr" className={estimate.free ? "free" : undefined}>
            {estimate.free
              ? t(estimate.engine === "offline" ? "estimate_offline" : "estimate_free")
              : estimate.cost_usd
                ? range(money(low), money(high))
                : "?"}
          </dd>
        </div>
      </dl>
      {estimate.input_tokens > 0 && (
        <small>
          {t("estimate_tokens")}{" "}
          <bdi dir="ltr">{range(n(tokens[0]), n(tokens[1]))}</bdi> · <bdi>{estimate.model}</bdi>
          {". "}
          {!estimate.free && t(estimate.calibrated ? "estimate_calibrated" : "estimate_rough")}
        </small>
      )}
      {estimate.engine === "free" && estimate.characters > 4000 && (
        <p className="notice">{t("estimate_free_limit", { count: n(estimate.characters) })}</p>
      )}
      {!estimate.free && !estimate.cost_usd && estimate.model && (
        <Price model={estimate.model} settings={settings} setSettings={setSettings} />
      )}
      <Problem value={problem} />
      <div className="actions">
        <button
          type="button"
          className="primary big"
          disabled={busy || !isReady(settings)}
          onClick={() => void act(async () => onStarted(await api<Job>("POST", `${path}/translate`, {})))}
        >
          {t(startLabel(estimate.strings, failed), { count: n(estimate.strings) })}
        </button>
        {!isReady(settings) && <small>{t("setup_needed")}</small>}
      </div>
    </section>
  );
}

/** Only Claude's prices are known here. */
function Price(props: { model: string; settings: Settings; setSettings: (settings: Settings) => void }) {
  const { t } = useText();
  const [input, setInput] = useState("");
  const [output, setOutput] = useState("");
  const [problem, setProblem] = useState<ProblemInfo | null>(null);
  const box = (label: string, value: string, set: (value: string) => void) => (
    <Field label={label}>
      {(id) => (
        <input id={id} type="number" min="0" max="10000" step="any" dir="ltr" required value={value} onChange={(e) => set(e.target.value)} />
      )}
    </Field>
  );
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        api<Settings>("PATCH", "/settings", { prices: { [props.model]: [Number(input), Number(output)] } }).then(
          props.setSettings,
          (error) => setProblem(toProblem(error)),
        );
      }}
    >
      <small>{t("price_hint")}</small>
      <div className="row">
        {box(t("price_input"), input, setInput)}
        {box(t("price_output"), output, setOutput)}
      </div>
      <Problem value={problem} />
      <div className="actions"><button>{t("price_save")}</button></div>
    </form>
  );
}
