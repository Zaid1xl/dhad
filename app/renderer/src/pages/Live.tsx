import { Play, RefreshCw, Square } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { HOTKEYS, type Hotkey, type LiveMode, type LiveSettings, type LiveState } from "../../../shared";
import { api, GENERAL_GAME, isReady, type Settings } from "../api";
import type { PageProps } from "../App";
import { isHeavy } from "../models";
import { toProblem, useText } from "../strings";
import { Advanced, Choice, Field, GameSelect, PageHead, Problem, type ProblemInfo } from "../ui";

type WindowInfo = { hwnd: number; title: string; exe: string; has_region: boolean };
type LiveChanges = Partial<Omit<LiveSettings, "hotkeys" | "mode">> & { hotkeys?: Partial<LiveSettings["hotkeys"]> };

const FONTS = [
  "IBM Plex Sans Arabic", "Segoe UI", "Tahoma", "Arial", "Dubai", "Sakkal Majalla",
  "Traditional Arabic", "Simplified Arabic", "Times New Roman",
];

export function LivePage({ settings, setSettings, games, openSettings }: PageProps) {
  const { t } = useText();
  const [state, setState] = useState<LiveState | null>(null);
  const [windows, setWindows] = useState<WindowInfo[]>([]);
  const [chosen, setChosen] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<ProblemInfo | null>(null);
  const { live } = settings;
  const ready = isReady(settings);

  const attempt = useCallback(async (action: () => Promise<unknown>) => {
    setBusy(true);
    setProblem(null);
    try {
      await action();
    } catch (error) {
      setProblem(toProblem(error));
    } finally {
      setBusy(false);
    }
  }, []);
  const refresh = useCallback(
    () => attempt(async () => setWindows(await api<WindowInfo[]>("GET", "/live/windows"))),
    [attempt],
  );

  useEffect(() => {
    void window.taarib.liveState().then(setState);
    void refresh();
    return window.taarib.onLiveState(setState);
  }, [refresh]);

  const save = (changes: LiveChanges) =>
    attempt(async () => setSettings(await api<Settings>("PATCH", "/settings", { live: changes })));

  // The window in use wins, unless the user is choosing another one.
  const picked = chosen ?? state?.window?.hwnd ?? null;
  const target = windows.find((w) => w.hwnd === picked);
  const running = state?.running ?? false;
  const full = live.mode === "full";
  const paid = ["claude", "openai", "gemini"].includes(settings.provider);
  const setMode = (mode: LiveMode) =>
    attempt(async () => {
      await api("PUT", "/live/mode", { mode });
      setSettings(await api<Settings>("GET", "/settings"));
    });
  const keys = (text: string) =>
    text.split(/(\{\w+\})/).map((part, i) => {
      const name = /^\{(\w+)\}$/.exec(part)?.[1] as Hotkey | undefined;
      return name ? <kbd key={i} dir="ltr">{live.hotkeys[name] || t("hotkey_none")}</kbd> : part;
    });

  return (
    <>
      <PageHead
        title={t("nav_live")}
        settings={settings}
        activity={running ? (state?.paused ? "live_paused" : "running") : undefined}
        onOpen={openSettings}
      />
      <ol className="steps launch">
        <li>
          <h2><label htmlFor="live-window">{t("step_window")}</label></h2>
          <div className="with-button">
            <select
              id="live-window"
              disabled={running}
              value={target?.hwnd ?? ""}
              onChange={(e) => setChosen(Number(e.target.value) || null)}
            >
              <option value="">{t("live_window_none")}</option>
              {windows.map((w) => <option key={w.hwnd} value={w.hwnd}>{w.title}</option>)}
            </select>
            <button type="button" disabled={busy || running} title={t("refresh")} aria-label={t("refresh")} onClick={() => void refresh()}>
              <RefreshCw size={18} aria-hidden />
            </button>
          </div>
          <small>{t("live_window_hint")}</small>
        </li>
        <li>
          <h2>{t("step_mode")}</h2>
          <Choice
            label={t("step_mode")}
            value={live.mode}
            onChange={(mode) => void setMode(mode)}
            options={(["region", "full"] as const).map((m) => ({
              value: m,
              label: t(`mode_${m}`),
              hint: t(`mode_${m}_hint`),
            }))}
          />
          {full && paid && <p className="notice small">{t("mode_full_paid")}</p>}
          {!full && <><button
            type="button"
            disabled={!target || busy}
            onClick={() =>
              void attempt(async () => {
                const failure = await window.taarib.pickRegion(target!.hwnd);
                setWindows(await api<WindowInfo[]>("GET", "/live/windows"));
                setProblem(failure);
              })
            }
          >
            {t(target?.has_region ? "region_change" : "region_draw")}
          </button>
          <small>{t(target?.has_region ? "region_saved" : "region_default")}</small></>}
        </li>
        <li>
          <h2>{t("step_start")}</h2>
          {running ? (
            <div className="actions">
              <button type="button" className="big stop" onClick={() => void attempt(() => api("POST", "/live/stop"))}>
                <Square size={18} fill="currentColor" aria-hidden /> {t("live_stop")}
              </button>
              <button type="button" onClick={() => void attempt(() => api("POST", "/live/pause"))}>
                {t(state?.paused ? "live_resume" : "live_pause")}
              </button>
            </div>
          ) : (
            <button
              type="button"
              className="primary big"
              disabled={!ready || !target || busy}
              onClick={() => void attempt(() => api("POST", "/live/start", { hwnd: target!.hwnd }))}
            >
              <Play size={20} fill="currentColor" aria-hidden /> {t("live_start")}
            </button>
          )}
          <small>{target || running ? keys(t("live_keys")) : t("live_choose_first")}</small>
          <Problem value={problem ?? state?.problem ?? null} />
        </li>
      </ol>
      {settings.provider === "ollama" && isHeavy(settings.models.ollama) && (
        <p className="tip">{t("live_heavy")}</p>
      )}

      <Advanced>
        <h2>{t("live_game")}</h2>
        <Field label={t("game")}>
          {(id) => (
            <GameSelect
              id={id}
              games={games}
              value={games.some((g) => g.id === live.game_id) ? live.game_id : GENERAL_GAME}
              onChange={(game_id) => void save({ game_id: game_id ?? GENERAL_GAME })}
            />
          )}
        </Field>

        <h2>{t("context")}</h2>
        <div className="actions">
          <label className="check">
            <input type="checkbox" checked={live.context} onChange={(e) => void save({ context: e.target.checked })} />
            {t("context_on")}
          </label>
          <button
            type="button"
            className="quiet"
            disabled={!state?.context.length}
            onClick={() => void attempt(() => api("DELETE", "/live/context"))}
          >
            {t("context_clear")}
          </button>
        </div>
        <small>{t(["free", "offline"].includes(settings.provider) ? "context_free" : "context_hint")}</small>
        {state?.context.length ? (
          <ol className="pairs">
            {state.context.map((line, i) => (
              <li key={i}>
                <p className="source" dir="ltr" lang="en">{line.text}</p>
                <div className="target"><p dir="rtl" lang="ar">{line.arabic}</p></div>
              </li>
            ))}
          </ol>
        ) : (
          <p className="empty">{t("context_empty")}</p>
        )}

        <h2>{t("look")}</h2>
        <Look key={`${live.font}-${live.size}-${live.opacity}`} live={live} save={save} />
        <Choice
          label={t("position")}
          value={live.position}
          onChange={(position) => void save({ position })}
          options={(["over", "above", "below"] as const).map((p) => ({ value: p, label: t(`position_${p}`) }))}
        />

        <h2>{t("hotkeys")}</h2>
        <p className="hint"><small>{t("hotkeys_hint")}</small></p>
        <div className="row">
          {HOTKEYS.map((name) => (
            <HotkeyField
              key={name}
              name={name}
              keys={live.hotkeys[name]}
              taken={state?.taken.includes(name) ?? false}
              onChange={(keys) => save({ hotkeys: { [name]: keys } })}
            />
          ))}
        </div>
      </Advanced>
    </>
  );
}

function Look({ live, save }: { live: LiveSettings; save: (changes: LiveChanges) => Promise<void> }) {
  const { t, n } = useText();
  const [font, setFont] = useState(live.font);
  const [size, setSize] = useState(live.size);
  const [opacity, setOpacity] = useState(live.opacity);
  // Sliders fire on every step, so save once the user lets go.
  const saveSize = () => size !== live.size && void save({ size });
  const saveOpacity = () => opacity !== live.opacity && void save({ opacity });
  return (
    <>
      <div className="sample">
        <p
          dir="rtl"
          lang="ar"
          style={{
            fontFamily: `"${font}", "IBM Plex Sans Arabic", sans-serif`,
            fontSize: size,
            background: `rgb(8 16 20 / ${opacity}%)`,
          }}
        >
          {t("look_sample")}
        </p>
      </div>
      <div className="row">
        <Field label={t("font")} hint={t("font_hint")}>
          {(id) => (
            <>
              <input
                id={id}
                dir="ltr"
                list={`${id}-list`}
                maxLength={200}
                value={font}
                onChange={(e) => {
                  setFont(e.target.value);
                  if (FONTS.includes(e.target.value)) void save({ font: e.target.value });
                }}
                onBlur={() => font.trim() && font !== live.font && void save({ font: font.trim() })}
              />
              <datalist id={`${id}-list`}>{FONTS.map((f) => <option key={f} value={f} />)}</datalist>
            </>
          )}
        </Field>
        <Field label={`${t("size")}: ${n(size)}`}>
          {(id) => (
            <input id={id} type="range" min={16} max={72} step={2} value={size}
              onChange={(e) => setSize(Number(e.target.value))} onPointerUp={saveSize} onBlur={saveSize} />
          )}
        </Field>
        <Field label={`${t("opacity")}: ${n(opacity)}%`}>
          {(id) => (
            <input id={id} type="range" min={0} max={100} step={5} value={opacity}
              onChange={(e) => setOpacity(Number(e.target.value))} onPointerUp={saveOpacity} onBlur={saveOpacity} />
          )}
        </Field>
      </div>
    </>
  );
}

function HotkeyField(props: {
  name: Hotkey;
  keys: string;
  taken: boolean;
  onChange: (keys: string) => Promise<void>;
}) {
  const { t } = useText();
  const [recording, setRecording] = useState(false);
  const label = t(`hotkey_${props.name}`);

  // Leaving the page mid-recording must not leave the hotkeys switched off.
  useEffect(() => {
    if (!recording) return;
    window.taarib.holdHotkeys(true);
    return () => window.taarib.holdHotkeys(false);
  }, [recording]);

  return (
    <Field label={label} hint={props.taken ? t("hotkey_taken") : undefined}>
      {(id) => (
        <input
          id={id}
          dir="ltr"
          readOnly
          className={props.taken ? "taken" : undefined}
          value={recording ? "" : props.keys}
          placeholder={recording ? t("hotkey_press") : t("hotkey_none")}
          onFocus={() => setRecording(true)}
          onBlur={() => setRecording(false)}
          onKeyDown={(event) => {
            if (event.key === "Tab") return;
            event.preventDefault();
            const input = event.currentTarget;
            if (event.key === "Escape") return input.blur();
            const keys = event.key === "Backspace" ? "" : accelerator(event.nativeEvent);
            if (keys === null) return;
            void props.onChange(keys).then(() => input.blur());
          }}
        />
      )}
    </Field>
  );
}

/** Uses the physical key, so it works the same with an Arabic keyboard layout. */
function accelerator(event: KeyboardEvent): string | null {
  const { code } = event;
  const key =
    /^Key([A-Z])$/.exec(code)?.[1] ??
    /^Digit(\d)$/.exec(code)?.[1] ??
    /^(F\d{1,2})$/.exec(code)?.[1] ??
    /^Arrow(\w+)$/.exec(code)?.[1] ??
    code.replace(/^Numpad(\d)$/, "num$1").match(/^(num\d|Space|Insert|Home|End|PageUp|PageDown)$/)?.[1];
  if (!key) return null;
  const modifiers = [event.ctrlKey && "Ctrl", event.altKey && "Alt", event.shiftKey && "Shift"].filter(Boolean);
  // A bare letter would stop working everywhere, in the game included. Function keys are fine.
  if (!/^F\d/.test(key) && !event.ctrlKey && !event.altKey) return null;
  return [...modifiers, key].join("+");
}
