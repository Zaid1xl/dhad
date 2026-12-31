import { useCallback, useEffect, useState } from "react";
import { api } from "../../api";
import { toProblem, useText } from "../../strings";
import { Choice, Problem, type ProblemInfo } from "../../ui";
import { Failures } from "./InstallTab";
import type { FileResult, FontFile, TabProps } from "./types";

export function FontsTab({ project, busy, act }: TabProps) {
  const { t, n } = useText();
  const [fonts, setFonts] = useState<FontFile[] | null>(null);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [font, setFont] = useState<"cairo" | "tajawal" | "own">("cairo");
  const [own, setOwn] = useState<string | null>(null);
  const [results, setResults] = useState<FileResult[]>([]);
  const [problem, setProblem] = useState<ProblemInfo | null>(null);
  const path = `/files/projects/${project.id}`;

  const load = useCallback(
    async (first = false) => {
      try {
        const found = await api<FontFile[]>("GET", `${path}/fonts`);
        setFonts(found);
        setProblem(null);
        if (first) setChosen(new Set(found.filter((f) => !f.arabic && !f.error).map((f) => f.path)));
      } catch (error) {
        setProblem(toProblem(error));
      }
    },
    [path],
  );
  useEffect(() => void load(true), [load]);

  function toggle(file: string) {
    const next = new Set(chosen);
    if (!next.delete(file)) next.add(file);
    setChosen(next);
  }
  async function pick() {
    const file = await window.taarib.pick("font");
    if (file) setOwn(file);
  }
  const run = (action: () => Promise<FileResult[]>) =>
    act(async () => {
      setResults(await action());
      await load();
    });

  return (
    <>
      <p className="lead">{t("fonts_intro")}</p>
      <Problem value={problem} />
      {!fonts && !problem && <p className="empty" role="status">{t("files_scanning")}</p>}
      {fonts?.length === 0 && (
        <div className="empty">
          <p>{t("fonts_none")}</p>
          <p>{t("fonts_none_hint")}</p>
        </div>
      )}
      {fonts && fonts.length > 0 && (
        <>
          <ul className="list ticks">
            {fonts.map((f) => (
              <li key={f.path}>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={chosen.has(f.path)}
                    disabled={f.error !== null}
                    onChange={() => toggle(f.path)}
                  />
                  <span dir="ltr">{f.path}</span>
                </label>
                <small className={f.arabic ? "status cached" : "status error"}>
                  {f.error ? t("error_bad_font") : t(f.arabic ? "fonts_arabic" : "fonts_no_arabic")}
                  {f.arabic && !f.shapes && Boolean(project.legacy) && ` · ${t("fonts_no_shapes")}`}
                </small>
                {f.state === "applied" && (
                  <button
                    type="button"
                    className="quiet"
                    disabled={busy}
                    onClick={() => void run(() => api<FileResult[]>("POST", `${path}/restore`, { paths: [f.path] }))}
                  >
                    {t("restore_one")}
                  </button>
                )}
                {f.state === "changed" && <small className="status error">{t("files_changed")}</small>}
              </li>
            ))}
          </ul>
          <Choice
            label={t("fonts_replace_with")}
            value={font}
            onChange={(value) => {
              setFont(value);
              if (value === "own" && !own) void pick();
            }}
            options={[
              { value: "cairo", label: "Cairo", hint: t("fonts_cairo") },
              { value: "tajawal", label: "Tajawal", hint: t("fonts_tajawal") },
              { value: "own", label: t("fonts_own"), hint: own?.split(/[\\/]/).pop() },
            ]}
          />
          {font === "own" && (
            <div className="actions"><button type="button" onClick={() => void pick()}>{t("fonts_pick")}</button></div>
          )}
          <Failures results={results} />
          <div className="actions after">
            <button
              type="button"
              className="primary big"
              disabled={busy || chosen.size === 0 || (font === "own" && !own)}
              onClick={() =>
                void run(() =>
                  api<FileResult[]>("POST", `${path}/fonts`, {
                    paths: [...chosen],
                    font: font === "own" ? own : font,
                  }),
                )
              }
            >
              {t("fonts_replace", { count: n(chosen.size) })}
            </button>
            <small>{t("fonts_backup")}</small>
          </div>
        </>
      )}
    </>
  );
}
