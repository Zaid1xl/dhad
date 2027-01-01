import { useCallback, useEffect, useState } from "react";
import { api } from "../../api";
import { toProblem, useText } from "../../strings";
import { Choice, FilePath, Problem, type ProblemInfo } from "../../ui";
import { Failures, LegacyHint } from "./InstallTab";
import { suggestedFonts, toggleFont } from "./review";
import type { FileResult, FontFile, TabProps } from "./types";

/** The names Unity's own editor uses. */
const KINDS = { font: "Unity Font", tmp_dynamic: "TMP Dynamic", tmp_static: "TMP SDF", file: "" };

export function FontsTab({ project, busy, act }: TabProps) {
  const { t, n, problem: text } = useText();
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
        if (first) setChosen(suggestedFonts(found));
      } catch (error) {
        setProblem(toProblem(error));
      }
    },
    [path],
  );
  useEffect(() => void load(true), [load]);

  async function pick() {
    const file = await window.taarib.pick("font");
    if (file) setOwn(file);
  }
  const run = (action: () => Promise<FileResult[]>) =>
    act(async () => {
      setResults(await action());
      await load();
    });

  const embedded = fonts?.some((f) => f.kind !== "file");

  return (
    <>
      <p className="lead">{t("fonts_intro")}</p>
      <Problem value={problem} />
      {!fonts && !problem && <p className="empty" role="status">{t("files_scanning")}</p>}
      {fonts?.length === 0 && (
        <div className="empty">
          <p>{t("fonts_none")}</p>
          <p>{t(project.files.some((f) => f.path.includes("|")) ? "pak_fonts_none_hint" : "fonts_none_hint")}</p>
        </div>
      )}
      {fonts && fonts.length > 0 && (
        <>
          {embedded && <p>{t("fonts_embedded")}</p>}
          <ul className="list ticks">
            {fonts.map((f) => (
              <li key={f.path}>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={chosen.has(f.path)}
                    disabled={f.error !== null}
                    onChange={() => setChosen(toggleFont(chosen, fonts, f.path))}
                  />
                  {f.kind === "file" ? (
                    <span><FilePath path={f.path.split("|")[0]} /></span>
                  ) : (
                    <span>
                      <span dir="ltr" className="path">{f.name}</span>
                      <small className="archive" title={f.path.split("|")[0]}>
                        <bdi dir="ltr">{KINDS[f.kind]} · {f.path.split("|")[0].split("/").pop()}</bdi>
                      </small>
                    </span>
                  )}
                </label>
                <small className={f.arabic ? "status cached" : "status error"}>
                  {f.error ? text(f.error.code) : t(f.arabic ? "fonts_arabic" : "fonts_no_arabic")}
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
                {f.state === "changed" && (
                  <>
                    <small className="status error">{t("files_changed")}</small>
                    <button
                      type="button"
                      className="quiet"
                      disabled={busy}
                      onClick={() =>
                        void act(async () => {
                          await api("POST", `${path}/accept`, { path: f.path.split("|")[0] });
                          await load(true);
                        })
                      }
                    >
                      {t("files_accept")}
                    </button>
                  </>
                )}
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
          {embedded && project.installed.some((f) => f.kind === "unity") && (
            <LegacyHint {...{ project, busy, act }} />
          )}
        </>
      )}
    </>
  );
}
