import { useId, useState } from "react";
import { api, ApiError, type Cloud, type Effort, isReady, type Provider, type Settings } from "../api";
import type { PageProps } from "../App";
import { toProblem, useText } from "../strings";
import { Ollama } from "./Ollama";
import { Advanced, Choice, ConfirmButton, Field, Problem, type ProblemInfo } from "../ui";

type Pro = Exclude<Provider, "free" | "offline">;
type Kind = "free" | "offline" | "pro";
type Changes = Partial<Omit<Settings, "models" | "live">> & { models?: Partial<Settings["models"]> };
type Save = (changes: Changes) => Promise<void>;

const PROS: Pro[] = ["claude", "openai", "gemini", "ollama"];

export function SettingsPage({ settings, setSettings }: PageProps) {
  const { t } = useText();
  const [problem, setProblem] = useState<ProblemInfo | null>(null);
  // What the user is looking at. It becomes the engine in use only once it can translate.
  const [viewing, setViewing] = useState<Provider>(settings.provider);
  const kind: Kind = viewing === "free" || viewing === "offline" ? viewing : "pro";

  const save: Save = async (changes) => {
    try {
      setSettings(await api<Settings>("PATCH", "/settings", changes));
      setProblem(null);
    } catch (error) {
      setProblem(toProblem(error));
    }
  };

  function view(provider: Provider) {
    setViewing(provider);
    if (isReady(settings, provider)) void save({ provider });
  }

  return (
    <>
      <h1>{t("nav_settings")}</h1>
      <Problem value={problem} />
      <div className="card engines">
        <Choice
          label={t("provider")}
          value={kind}
          onChange={(next) =>
            // Going to Pro prefers an engine that is already connected.
            view(next !== "pro" ? next : (PROS.find((p) => isReady(settings, p)) ?? "claude"))
          }
          options={(["free", "offline", "pro"] as const).map((k) => ({
            value: k,
            label: t(`provider_${k}`),
            hint: t(`provider_${k}_hint`),
          }))}
        />
      </div>

      {kind === "offline" && <Offline settings={settings} setSettings={setSettings} />}
      {kind === "free" && <p className="hint"><small>{t("free_privacy")}</small></p>}
      {viewing !== "free" && viewing !== "offline" && (
        <section className="panel">
          <Choice
            label={t("pro_which")}
            value={viewing}
            onChange={view}
            options={PROS.map((p) => ({ value: p, label: t(`provider_${p}`) }))}
          />
          {viewing === "ollama" ? (
            <>
              <Ollama settings={settings} setSettings={setSettings} save={save} />
              <Advanced>
                <SavedInput
                  label={t("ollama_url")}
                  value={settings.ollama_url}
                  onSave={(ollama_url) => save({ ollama_url })}
                />
              </Advanced>
            </>
          ) : (
            <Engine key={viewing} provider={viewing} settings={settings} setSettings={setSettings} save={save} />
          )}
        </section>
      )}

      <div className="card">
        <Choice
          label={t("language")}
          value={settings.ui_language}
          onChange={(ui_language) => void save({ ui_language })}
          options={[{ value: "ar", label: "العربية" }, { value: "en", label: "English" }]}
        />
        <label className="check">
          <input
            type="checkbox"
            checked={settings.auto_update}
            onChange={(e) => void save({ auto_update: e.target.checked })}
          />
          {t("auto_update")}
        </label>
        <p className="hint"><small>{t("auto_update_hint")}</small></p>
      </div>

      {kind === "free" && (
        <Advanced>
          <SavedInput
            label={t("free_email")}
            hint={t("free_email_hint")}
            type="email"
            value={settings.free_email}
            onSave={(free_email) => save({ free_email })}
          />
        </Advanced>
      )}
    </>
  );
}

function Offline(props: { settings: Settings; setSettings: (settings: Settings) => void }) {
  const { t } = useText();
  const { status, progress, error } = props.settings.offline;
  const [problem, setProblem] = useState<ProblemInfo | null>(null);

  async function send(method: "POST" | "DELETE") {
    try {
      props.setSettings(await api<Settings>(method, "/offline"));
      setProblem(null);
    } catch (failure) {
      setProblem(toProblem(failure));
    }
  }

  return (
    <section className="panel">
      {status === "absent" && (
        <>
          <div className="actions">
            <button type="button" className="primary big" onClick={() => void send("POST")}>
              {t("offline_download")}
            </button>
          </div>
          <small>{t("offline_about")}</small>
        </>
      )}
      {status === "downloading" && (
        <>
          <label className="download">
            <span>
              {progress < 1 ? t("offline_downloading") : t("offline_preparing")}{" "}
              {progress < 1 && <bdi>{Math.floor(progress * 100)}%</bdi>}
            </span>
            <progress value={progress < 1 ? progress : undefined} />
          </label>
          <div className="actions">
            <button type="button" onClick={() => void send("DELETE")}>{t("cancel")}</button>
          </div>
          <small>{t("offline_continue")}</small>
        </>
      )}
      {status === "ready" && (
        <>
          <p className="status cached" role="status">{t("offline_ready")}</p>
          <Advanced>
            <small>{t("offline_credit")}</small>
            <div className="actions">
              <ConfirmButton label={t("offline_delete")} onConfirm={() => void send("DELETE")} />
            </div>
          </Advanced>
        </>
      )}
      <Problem value={problem ?? error} />
    </section>
  );
}

function Engine(props: {
  provider: Cloud;
  settings: Settings;
  setSettings: (settings: Settings) => void;
  save: Save;
}) {
  const { t } = useText();
  const { provider, settings, setSettings, save } = props;
  const [key, setKey] = useState("");
  const [models, setModels] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<ProblemInfo | null>(null);
  const hasKey = settings.has_key[provider];
  const ready = isReady(settings, provider);
  const active = ready && settings.provider === provider;

  async function attempt(action: () => Promise<void>) {
    setBusy(true);
    setProblem(null);
    try {
      await action();
    } catch (error) {
      setProblem(toProblem(error));
    } finally {
      setBusy(false);
    }
  }

  /** Saves the key, proves it by listing the models, and switches to the engine if it can work. */
  const connect = () =>
    attempt(async () => {
      let now = settings;
      if (key.trim()) {
        now = await api<Settings>("PUT", `/keys/${provider}`, { key });
        setKey("");
      }
      try {
        setModels(await api<string[]>("GET", `/models/${provider}`));
      } catch (error) {
        // A rejected key must not stay behind and look connected.
        if (error instanceof ApiError && error.code === "auth") {
          now = await api<Settings>("DELETE", `/keys/${provider}`);
        }
        setSettings(now);
        throw error;
      }
      if (isReady(now, provider)) now = await api<Settings>("PATCH", "/settings", { provider });
      setSettings(now);
    });

  const model = (
    <ModelInput
      key={settings.models[provider]}
      value={settings.models[provider]}
      models={models}
      onSave={(name) =>
        // Choosing a model is the last step for engines without a preset one.
        save({ models: { [provider]: name }, ...(name && hasKey && { provider }) })
      }
    />
  );
  const needsModel = !settings.models[provider];

  return (
    <>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void connect();
        }}
      >
        <Field label={t("api_key")} hint={t("key_missing")}>
          {(id) => (
            <input
              id={id}
              type="password"
              dir="ltr"
              autoComplete="off"
              maxLength={200}
              placeholder={t(hasKey ? "replace_key" : "paste_key")}
              value={key}
              onChange={(e) => setKey(e.target.value)}
            />
          )}
        </Field>
        <div className="actions">
          <button className={ready ? undefined : "primary"} disabled={busy || (!hasKey && !key.trim())}>
            {t(hasKey && key.trim() ? "key_replace" : ready && !active ? "use_engine" : "connect")}
          </button>
          <span role="status" className={active ? "status cached" : "status"}>
            {active
              ? t("connected")
              : needsModel && models
                ? t("pick_model")
                : settings.provider === "free" && t("pro_pending")}
          </span>
        </div>
      </form>
      <Problem value={problem} />
      {needsModel && models && model}

      <Advanced>
        {!needsModel && model}
        {provider === "claude" && (
          <>
            <Choice
              label={t("effort")}
              value={settings.effort}
              onChange={(effort) => void save({ effort })}
              options={(["low", "medium", "high"] as Effort[]).map((e) => ({ value: e, label: t(`effort_${e}`) }))}
            />
            <small>{t("effort_hint")}</small>
          </>
        )}
        {hasKey && (
          <div className="actions">
            <ConfirmButton
              label={t("key_delete")}
              onConfirm={() =>
                void attempt(async () => setSettings(await api<Settings>("DELETE", `/keys/${provider}`)))
              }
            />
          </div>
        )}
      </Advanced>
    </>
  );
}

function ModelInput(props: { value: string; models: string[] | null; onSave: (name: string) => Promise<void> }) {
  const { t } = useText();
  const [model, setModel] = useState(props.value);
  const listId = useId();
  const save = (name: string) => name.trim() !== props.value && void props.onSave(name.trim());
  return (
    <Field label={t("model")} hint={t("model_hint")}>
      {(id) => (
        <>
          <input
            id={id}
            dir="ltr"
            list={listId}
            spellCheck={false}
            value={model}
            onChange={(e) => {
              setModel(e.target.value);
              if (props.models?.includes(e.target.value)) save(e.target.value); // picked from the list
            }}
            onBlur={() => save(model)}
          />
          <datalist id={listId}>{props.models?.map((m) => <option key={m} value={m} />)}</datalist>
        </>
      )}
    </Field>
  );
}

function SavedInput(props: {
  label: string;
  hint?: string;
  type?: string;
  value: string;
  onSave: (value: string) => Promise<void>;
}) {
  const [value, setValue] = useState(props.value);
  return (
    <Field label={props.label} hint={props.hint}>
      {(id) => (
        <input
          id={id}
          type={props.type ?? "text"}
          dir="ltr"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onBlur={() => value.trim() !== props.value && void props.onSave(value.trim())}
        />
      )}
    </Field>
  );
}
