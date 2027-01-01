import { Bug, Download, FolderGit2, FolderOpen, RefreshCw, Star } from "lucide-react";
import { useEffect, useState } from "react";
import { DEVELOPER, hasRepo, type Link } from "../../../app-links";
import type { DownloadState, UpdateCheck, UpdateNotice } from "../../../shared";
import { type Key, useText } from "../strings";

const CHECKED = "update_checked"; // when, in localStorage

const BUTTONS: { link: Link; label: Key; icon: typeof Star }[] = [
  { link: "github", label: "about_github", icon: FolderGit2 },
  { link: "star", label: "about_star", icon: Star },
  { link: "issues", label: "about_issue", icon: Bug },
];

const CREDITS = [
  ["IBM Plex Sans Arabic, Cairo, Tajawal", "SIL Open Font License 1.1"],
  ["OPUS-MT (University of Helsinki)", "CC BY 4.0"],
  ["RapidOCR, PaddleOCR, OpenCV, SentencePiece", "Apache 2.0"],
  ["Electron, React, FastAPI, CTranslate2, ONNX Runtime, fontTools, arabic-reshaper, UnityPy, Brotli", "MIT"],
  ["cryptography", "Apache 2.0 / BSD"],
  ["python-zstandard, python-lz4, fsspec", "BSD"],
  ["python-bidi", "LGPL 3.0"],
  ["pyooz, ooz (separate helper program)", "GPL 3.0"],
  ["Lucide", "ISC"],
  ["Python", "PSF License"],
];

export function AboutPage() {
  const { t, language } = useText();
  return (
    <>
      <h1>{t("nav_about")}</h1>
      <section className="card identity">
        <img src="./logo.png" alt="" />
        <div>
          <strong>{t("app")}</strong>
          <p>{t("about_text")}</p>
          <dl>
            <div><dt>{t("about_version")}</dt><dd dir="ltr">v{__APP_VERSION__}</dd></div>
            <div><dt>{t("about_released")}</dt><dd dir="ltr">{__BUILD_DATE__}</dd></div>
          </dl>
        </div>
      </section>

      <Updates />

      <section className="card">
        <h2>{t("about_developer")}</h2>
        <p className="developer">{DEVELOPER[language]}</p>
        <div className="actions">
          {BUTTONS.map(({ link, label, icon: Icon }) => (
            <button
              key={link}
              type="button"
              className="with-icon"
              disabled={!hasRepo()}
              onClick={() => window.taarib.openLink(link)}
            >
              <Icon size={18} aria-hidden /> {t(label)}
            </button>
          ))}
        </div>
        {!hasRepo() && <small>{t("about_no_repo")}</small>}
      </section>

      <section className="card">
        <div className="actions">
          <button type="button" className="with-icon" onClick={() => window.taarib.openDataFolder()}>
            <FolderOpen size={18} aria-hidden /> {t("about_data")}
          </button>
          <small>{t("about_data_hint")}</small>
        </div>
        <details className="credits">
          <summary>{t("about_credits")}</summary>
          <p><small>{t("about_credits_text")}</small></p>
          <dl dir="ltr">
            {CREDITS.map(([names, licence]) => <div key={names}><dt>{names}</dt><dd>{licence}</dd></div>)}
          </dl>
        </details>
      </section>
    </>
  );
}

const RESULT: Record<Exclude<UpdateCheck["status"], "available">, Key> = {
  current: "update_current",
  not_set_up: "update_not_set_up",
  no_release: "update_no_release",
  offline: "update_offline",
  limited: "update_limited",
  failed: "update_failed",
};

function Updates() {
  const { t, n, language } = useText();
  const [checking, setChecking] = useState(false);
  const [result, setResult] = useState<UpdateCheck | null>(null);
  const [checked, setChecked] = useState(() => localStorage.getItem(CHECKED));
  const [download, setDownload] = useState<DownloadState>({ status: "idle", progress: 0 });
  useEffect(() => window.taarib.onUpdateProgress(setDownload), []);
  // What the background check found is shown as if the user had asked.
  useEffect(() => {
    const show = (notice: UpdateNotice | null) => {
      if (!notice) return;
      setResult({ status: "available", release: notice.release });
      setChecked((last) => (last && last > notice.at ? last : notice.at));
    };
    void window.taarib.updateNotice().then(show);
    return window.taarib.onUpdateNotice(show);
  }, []);

  async function check() {
    setChecking(true);
    try {
      const found = await window.taarib.checkUpdate();
      setResult(found);
      if (found.status === "failed" || found.status === "available" || found.status === "current") {
        setDownload((now) => (now.status === "failed" ? { status: "idle", progress: 0 } : now));
      }
      if (["available", "current", "no_release"].includes(found.status)) {
        const now = new Date().toISOString();
        localStorage.setItem(CHECKED, now);
        setChecked(now);
      }
    } catch {
      setResult({ status: "failed" });
    } finally {
      setChecking(false);
    }
  }

  const release = result?.status === "available" ? result.release : null;
  const busy = download.status === "downloading";
  const when = checked && new Intl.DateTimeFormat(language === "ar" ? "ar-u-nu-latn-ca-gregory" : "en", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(checked));

  return (
    <section className="card">
      <h2>{t("update_title")}</h2>
      <div className="actions">
        <button
          type="button"
          className={release ? "with-icon" : "primary big"}
          disabled={checking || busy}
          onClick={() => void check()}
        >
          <RefreshCw size={18} className={checking ? "spin" : undefined} aria-hidden />
          {t(checking ? "update_checking" : "update_check")}
        </button>
        <small>{when ? t("update_checked", { when }) : t("update_never")}</small>
      </div>

      <div role="status">
        {result && result.status !== "available" && !checking && (
          <p className={result.status === "current" ? "status cached" : "status"}>
            {result.status === "current" && "✓ "}
            {t(RESULT[result.status])}
          </p>
        )}
      </div>

      {release && (
        <div className="release">
          <p className="release-head">
            <span className="badge">{t("update_available")} <bdi dir="ltr">v{release.version}</bdi></span>
            {release.date && <small dir="ltr">{release.date}</small>}
          </p>
          {release.notes && (
            <>
              <h3>{t("update_notes")}</h3>
              <p className="notes" dir="auto" tabIndex={0}>{release.notes}</p>
            </>
          )}
          {busy ? (
            <>
              <label className="download">
                <span>{t("update_downloading")} <bdi dir="ltr">{Math.floor(download.progress * 100)}%</bdi></span>
                <progress value={download.progress} />
              </label>
              <div className="actions">
                <button type="button" onClick={() => window.taarib.cancelUpdate()}>{t("cancel")}</button>
              </div>
            </>
          ) : download.status === "ready" ? (
            <div className="actions">
              <button type="button" className="primary big" onClick={() => window.taarib.installUpdate()}>
                {t("update_install")}
              </button>
              <small>{t("update_install_hint")}</small>
            </div>
          ) : (
            <div className="actions">
              <button type="button" className="primary big" onClick={() => window.taarib.downloadUpdate()}>
                <Download size={20} aria-hidden /> {t("update_download")}
              </button>
              <small>
                {release.installer
                  ? release.size > 0 && <bdi dir="ltr">{n(Math.round(release.size / 1e6))} MB</bdi>
                  : t("update_in_browser")}
              </small>
            </div>
          )}
          {download.status === "failed" && <p className="problem" role="alert">{t("update_download_failed")}</p>}
        </div>
      )}
    </section>
  );
}
