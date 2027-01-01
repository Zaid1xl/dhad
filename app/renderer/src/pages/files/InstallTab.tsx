import { useEffect, useState } from "react";
import { api } from "../../api";
import { useText } from "../../strings";
import { Advanced, ConfirmButton, Field, FilePath } from "../../ui";
import type { FileResult, FontFile, TabProps } from "./types";

export function Failures({ results }: { results: FileResult[] }) {
  const { problem } = useText();
  const failed = results.filter((r) => r.error);
  if (failed.length === 0) return null;
  return (
    <ul className="problem" role="alert">
      {failed.map((r) => (
        <li key={r.path}><FilePath path={r.path} />: {problem(r.error!.code)}</li>
      ))}
    </ul>
  );
}

/** TextMeshPro and Unity's older text do not join Arabic letters themselves. */
export function LegacyHint({ project, busy, act }: TabProps) {
  const { t } = useText();
  if (project.legacy) return null;
  return (
    <div className="notice stacked small">
      <strong>{t("unity_legacy")}</strong>
      <p>{t("unity_legacy_hint")}</p>
      <div className="actions">
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            void act(async () => void (await api("PATCH", `/files/projects/${project.id}`, { legacy: true })))
          }
        >
          {t("unity_legacy_on")}
        </button>
      </div>
    </div>
  );
}

export function InstallTab({ project, busy, act }: TabProps) {
  const { t, n } = useText();
  const [results, setResults] = useState<FileResult[]>([]);
  const [last, setLast] = useState<"install_ok" | "restore_ok">("install_ok");
  const [zip, setZip] = useState<{ path: string; left_out: number } | null>(null);
  const [fonts, setFonts] = useState<FontFile[] | null>(null);
  const path = `/files/projects/${project.id}`;
  useEffect(() => {
    let left = false;
    void api<FontFile[]>("GET", `${path}/fonts`).then((found) => left || setFonts(found), () => {});
    return () => {
      left = true;
    };
  }, [path]);
  const done = project.files.reduce((sum, f) => sum + f.done, 0);
  const total = project.files.reduce((sum, f) => sum + f.strings, 0);
  const installed = project.installed;
  const changed = installed.some((f) => f.state === "changed");
  const outdated = project.files.some((f) => f.state === "outdated");
  const hasFont = installed.some((f) => f.kind === "font" || f.kind === "unity");
  const inPaks = project.files.some((f) => f.path.includes("|"));
  const embedded = fonts?.some((f) => f.kind !== "file");

  const run = (action: () => Promise<FileResult[]>, success: "install_ok" | "restore_ok") =>
    act(async () => {
      const list = await action();
      setResults(list);
      setLast(success);
    });

  const succeeded = results.filter((r) => !r.error).length;
  const outcome = (action: typeof last) =>
    last === action && (
      <>
        {succeeded > 0 && <p role="status" className="status cached">{t(action, { count: n(succeeded) })}</p>}
        <Failures results={results} />
      </>
    );

  return (
    <>
      <ol className="steps">
        <li>
          <h2>{t("install_title")}</h2>
          <button
            type="button"
            className="primary big"
            disabled={busy || done === 0 || !project.exists}
            onClick={() => void run(() => api<FileResult[]>("POST", `${path}/install`), "install_ok")}
          >
            {t(outdated ? "install_update" : "install")}
          </button>
          <small>{t(done === 0 ? "install_nothing" : done < total ? "install_hint" : "install_hint_all", { done: n(done), total: n(total) })}</small>
          {outcome("install_ok")}
          {embedded && !hasFont && !fonts!.some((f) => f.kind !== "file" && f.arabic) && (
            <div className="notice stacked small">
              <strong>{t("fonts_packed")}</strong>
              <p>{t("fonts_lacking_hint")}</p>
            </div>
          )}
          {project.pak_fonts.added.length > 0 && (
            <small>{t("pak_fonts_added", { names: project.pak_fonts.added.join(", ") })}</small>
          )}
          {project.pak_fonts.failed.length > 0 && (
            <p className="notice small">{t("pak_fonts_failed", { names: project.pak_fonts.failed.join(", ") })}</p>
          )}
          {fonts?.length === 0 && !inPaks && (
            <div className="notice stacked small">
              <strong>{t("fonts_packed")}</strong>
              <p>{t("fonts_packed_hint")}</p>
            </div>
          )}
        </li>
        <li>
          <h2>{t("arabic_look")}</h2>
          {installed.some((f) => f.kind === "unity") && <LegacyHint {...{ project, busy, act }} />}
          <label className="check">
            <input
              type="checkbox"
              checked={Boolean(project.legacy)}
              disabled={busy}
              onChange={(e) => {
                const legacy = e.target.checked;
                void act(async () => void (await api("PATCH", path, { legacy })));
              }}
            />
            {t("legacy")}
          </label>
          <small>{t("legacy_hint")}</small>
          <small>{t("legacy_not_boxes")}</small>
          {Boolean(project.legacy) && (
            <Field label={t("wrap")} hint={t("wrap_hint")}>
              {(id) => (
                <input
                  id={id}
                  key={project.wrap}
                  type="number"
                  dir="ltr"
                  min={0}
                  max={500}
                  defaultValue={project.wrap}
                  onBlur={(e) => {
                    const wrap = Math.min(500, Math.max(0, Math.round(Number(e.target.value) || 0)));
                    if (wrap !== project.wrap) void act(async () => void (await api("PATCH", path, { wrap })));
                  }}
                />
              )}
            </Field>
          )}
        </li>
        <li>
          <h2>{t("share_title")}</h2>
          <button
            type="button"
            disabled={busy || (done === 0 && !hasFont) || !project.exists}
            onClick={() =>
              void act(async () => {
                const target = await window.taarib.saveZip(`${project.name} - Arabic`);
                if (!target) return;
                setZip(await api<{ path: string; left_out: number }>("POST", `${path}/export`, { path: target }));
              })
            }
          >
            {t("export")}
          </button>
          <small>{t("export_hint")}</small>
          {zip && (
            <p role="status" className="status cached">
              {t("export_ok")}{" "}
              <button type="button" className="quiet" onClick={() => window.taarib.reveal(zip.path)}>{t("show_file")}</button>
            </p>
          )}
          {zip !== null && zip.left_out > 0 && <small>{t("export_left_out")}</small>}
        </li>
      </ol>

      <h2>{t("restore_title")}</h2>
      {outcome("restore_ok")}
      {installed.length === 0 ? (
        <p className="empty">{t("restore_none")}</p>
      ) : (
        <>
          <ul className="list ticks">
            {installed.map((f) => (
              <li key={f.path}>
                <span><FilePath path={f.path} /></span>
                <small className={f.state === "applied" ? "status cached" : "status error"}>
                  {t(f.state === "applied" ? `patched_${f.kind}` : f.state === "changed" ? "files_changed" : "error_file_missing")}
                </small>
              </li>
            ))}
          </ul>
          {changed && <p className="notice">{t("restore_changed")}</p>}
          <div className="actions after">
            {changed ? (
              <ConfirmButton
                label={t("restore_force")}
                disabled={busy}
                onConfirm={() => void run(() => api<FileResult[]>("POST", `${path}/restore`, { force: true }), "restore_ok")}
              />
            ) : (
              <button
                type="button"
                disabled={busy}
                onClick={() => void run(() => api<FileResult[]>("POST", `${path}/restore`, {}), "restore_ok")}
              >
                {t("restore")}
              </button>
            )}
          </div>
        </>
      )}
      <Advanced>
        <small>{t("backups_hint")}</small>
        <small dir="ltr">{project.backups}</small>
      </Advanced>
    </>
  );
}
