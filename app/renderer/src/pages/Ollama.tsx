import { useCallback, useEffect, useRef, useState } from "react";
import { api, type OllamaModel, type OllamaState, type Settings } from "../api";
import { type Key, toProblem, useText } from "../strings";
import { Field, Problem, type ProblemInfo } from "../ui";

const CUSTOM = "?custom"; // cannot be a model's name
const RECHECK_MS = 2500;

/** Ollama reads a name without a tag as its "latest" one. */
const fullName = (name: string) => (/:[^/]*$/.test(name) ? name : `${name}:latest`);
const described = (model: OllamaModel) => `model_${model.name.replace(/\W/g, "_")}` as Key;

/** Everything from installing Ollama to choosing a model, one step at a time. */
export function Ollama(props: {
  settings: Settings;
  setSettings: (settings: Settings) => void;
  save: (changes: { provider: "ollama"; models: { ollama: string } }) => Promise<void>;
}) {
  const { t, n } = useText();
  const { settings, setSettings, save } = props;
  const [state, setState] = useState<OllamaState | null>(null);
  const [choice, setChoice] = useState<string | null>(null);
  const [custom, setCustom] = useState<string | null>(null); // the name being typed
  const [busy, setBusy] = useState(false);
  const [asked, setAsked] = useState(false); // the install window was opened
  const [problem, setProblem] = useState<ProblemInfo | null>(null);
  const pull = settings.ollama_pull;
  const pulling = pull?.active ?? false;

  const check = useCallback(async () => setState(await api<OllamaState>("GET", "/ollama")), []);
  const attempt = async (action: () => Promise<void>) => {
    setBusy(true);
    setProblem(null);
    try {
      await action();
    } catch (error) {
      setProblem(toProblem(error));
    } finally {
      setBusy(false);
    }
  };

  // Notices by itself when an installation finishes or Ollama starts or stops.
  useEffect(() => {
    const look = () => void check().catch((error) => setProblem(toProblem(error)));
    look();
    const timer = setInterval(() => void check().catch(() => {}), RECHECK_MS);
    return () => clearInterval(timer);
  }, [check, settings.ollama_url]);

  // A finished download is already the model in use.
  const was = useRef(pulling);
  useEffect(() => {
    if (was.current && !pulling) {
      void check().catch(() => {});
      if (!pull) {
        setChoice(null);
        setCustom(null);
      }
    }
    was.current = pulling;
  }, [pulling, pull, check]);

  if (!state) return problem ? <Problem value={problem} /> : <p role="status">{t("ollama_checking")}</p>;

  if (!state.running) {
    const recheck = (
      <button type="button" disabled={busy} onClick={() => void attempt(check)}>{t("ollama_recheck")}</button>
    );
    if (!state.local) {
      return (
        <>
          <p className="status error" role="status">{t("ollama_no_answer")} <bdi dir="ltr">{settings.ollama_url}</bdi></p>
          <div className="actions">{recheck}</div>
          <Problem value={problem} />
        </>
      );
    }
    if (!state.installed) {
      return (
        <>
          <div className="actions">
            <button
              type="button"
              className="primary big"
              disabled={busy || state.installing}
              onClick={() =>
                void attempt(async () => {
                  setState(await api<OllamaState>("POST", "/ollama/install"));
                  setAsked(true);
                })
              }
            >
              {t("ollama_install")}
            </button>
            {(asked || state.installing) && recheck}
          </div>
          <small role="status">
            {t(state.installing ? "ollama_installing" : asked ? "ollama_not_found" : "ollama_install_hint")}
          </small>
          {asked && !state.installing && (
            <div className="actions">
              <button type="button" className="quiet" onClick={() => window.taarib.openLink("ollama")}>
                {t("ollama_website")}
              </button>
            </div>
          )}
          <Problem value={problem} />
        </>
      );
    }
    return (
      <>
        <div className="actions">
          <button
            type="button"
            className="primary big"
            disabled={busy}
            onClick={() => void attempt(async () => setState(await api<OllamaState>("POST", "/ollama/start")))}
          >
            {t(busy ? "ollama_starting" : "connect")}
          </button>
        </div>
        <small>{t("ollama_stopped")}</small>
        <Problem value={problem} />
      </>
    );
  }

  const saved = settings.models.ollama;
  const name = custom ?? choice ?? (saved || (state.models.find((m) => m.installed) ?? state.models.find((m) => m.best)!).name);
  const model = state.models.find((m) => m.name === fullName(name));
  const typing = custom !== null || !model;
  const installed = model?.installed ?? false;
  const active = installed && settings.provider === "ollama" && saved === model!.name;

  const use = (chosen: string) =>
    attempt(async () => {
      await save({ provider: "ollama", models: { ollama: chosen } });
      setChoice(null);
      setCustom(null);
    });

  return (
    <>
      <p className="status cached" role="status">{t("ollama_running")}</p>
      <ModelPicker
        models={state.models}
        value={typing ? CUSTOM : model!.name}
        disabled={pulling || busy}
        onChange={(value) => {
          if (value === CUSTOM) return setCustom("");
          setCustom(null);
          setChoice(value);
          if (state.models.find((m) => m.name === value)?.installed) void use(value);
        }}
      />
      {typing && (
        <Field label={t("model_custom_name")} hint={t("model_custom_hint")}>
          {(id) => (
            <input
              id={id}
              dir="ltr"
              spellCheck={false}
              maxLength={200}
              placeholder="llama3.2:3b"
              disabled={pulling}
              value={custom ?? name}
              onChange={(e) => setCustom(e.target.value.trim())}
            />
          )}
        </Field>
      )}

      {pulling ? (
        <>
          <label className="download">
            <span>{t("model_downloading")} <bdi dir="ltr">{pull!.model} · {Math.floor(pull!.progress * 100)}%</bdi></span>
            <progress value={pull!.progress} />
          </label>
          <div className="actions">
            <button
              type="button"
              onClick={() => void attempt(async () => setSettings(await api<Settings>("DELETE", "/ollama/pull")))}
            >
              {t("cancel")}
            </button>
            <small>{t("model_continue")}</small>
          </div>
        </>
      ) : active ? (
        <p className="status cached" role="status">{t("connected")}</p>
      ) : (
        <div className="actions">
          {installed ? (
            <button type="button" className="primary" disabled={busy} onClick={() => void use(model!.name)}>
              {t("use_engine")}
            </button>
          ) : (
            <button
              type="button"
              className="primary big"
              disabled={busy || !name}
              onClick={() =>
                void attempt(async () =>
                  setSettings(await api<Settings>("POST", "/ollama/pull", { model: name })),
                )
              }
            >
              {t("model_download")}
              {model && <bdi dir="ltr">({n(model.gigabytes)} GB)</bdi>}
            </button>
          )}
        </div>
      )}
      <Problem value={problem ?? (pulling ? null : (pull?.error ?? null))} />
    </>
  );
}

function ModelPicker(props: {
  models: OllamaModel[];
  value: string;
  disabled: boolean;
  onChange: (value: string) => void;
}) {
  const { t, n } = useText();
  const row = (model: OllamaModel) => (
    <span className="model">
      <span>
        <strong dir="ltr">{model.name}</strong>
        {model.best && <em>⭐ {t("model_best")}</em>}
        <bdi dir="ltr">{n(model.gigabytes)} GB</bdi>
        <span className={model.installed ? "status cached" : "status"}>
          {t(model.installed ? "model_installed" : "model_absent")}
        </span>
      </span>
      <small>{t(model.tier === "own" ? "model_yours" : described(model))}</small>
    </span>
  );
  const current = props.models.find((m) => m.name === props.value);
  return (
    <Field label={t("model")}>
      {(id) => (
        <select
          id={id}
          className="models"
          disabled={props.disabled}
          value={props.value}
          onChange={(e) => props.onChange(e.target.value)}
        >
          <button type="button">{current ? row(current) : t("model_custom")}</button>
          {(["light", "quality", "own"] as const).map((tier) => {
            const models = props.models.filter((m) => m.tier === tier);
            return models.length > 0 && (
              <optgroup key={tier} label={t(`tier_${tier}`)}>
                {models.map((model) => <option key={model.name} value={model.name}>{row(model)}</option>)}
              </optgroup>
            );
          })}
          <option value={CUSTOM}>{t("model_custom")}</option>
        </select>
      )}
    </Field>
  );
}
