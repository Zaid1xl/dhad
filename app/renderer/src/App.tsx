import { BookOpen, Download, FolderOpen, Info, Languages, MonitorPlay, Settings2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, type Game, type Settings } from "./api";
import { AboutPage } from "./pages/About";
import { FilesPage } from "./pages/files/FilesPage";
import { GlossaryPage } from "./pages/Games";
import { LivePage } from "./pages/Live";
import { SettingsPage } from "./pages/Settings";
import { TranslatePage } from "./pages/Translate";
import type { UpdateNotice } from "../../shared";
import { type Key, LanguageContext, toProblem, useText } from "./strings";
import { Problem, type ProblemInfo } from "./ui";

type Page = "live" | "files" | "translate" | "glossary" | "settings" | "about";

const NAV: { page: Page; label: Key; icon: typeof Languages }[] = [
  { page: "live", label: "nav_live", icon: MonitorPlay },
  { page: "files", label: "nav_files", icon: FolderOpen },
  { page: "translate", label: "nav_translate", icon: Languages },
  { page: "glossary", label: "nav_games", icon: BookOpen },
  { page: "settings", label: "nav_settings", icon: Settings2 },
  { page: "about", label: "nav_about", icon: Info },
];

export function App() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [games, setGames] = useState<Game[]>([]);
  const [problem, setProblem] = useState<ProblemInfo | null>(null);

  const reloadGames = useCallback(async () => setGames(await api<Game[]>("GET", "/games")), []);
  const load = useCallback(async () => {
    setProblem(null);
    try {
      await reloadGames();
      setSettings(await api<Settings>("GET", "/settings"));
    } catch (error) {
      setProblem(toProblem(error));
    }
  }, [reloadGames]);
  useEffect(() => void load(), [load]);

  // The offline engine and Ollama's models download in the background, whichever page is open.
  const downloading = settings?.offline.status === "downloading" || settings?.ollama_pull?.active;
  useEffect(() => {
    if (!downloading) return;
    const timer = setInterval(() => {
      api<Settings>("GET", "/settings").then(setSettings, () => {}); // the next tick tries again
    }, 700);
    return () => clearInterval(timer);
  }, [downloading]);

  const language = settings?.ui_language ?? "ar";
  useEffect(() => {
    document.documentElement.lang = language;
    document.documentElement.dir = language === "ar" ? "rtl" : "ltr";
  }, [language]);

  return (
    <LanguageContext value={language}>
      {settings ? (
        <Shell settings={settings} setSettings={setSettings} games={games} reloadGames={reloadGames} />
      ) : (
        <Splash problem={problem} retry={load} />
      )}
    </LanguageContext>
  );
}

function Splash({ problem, retry }: { problem: ProblemInfo | null; retry: () => void }) {
  const { t } = useText();
  return (
    <div className="splash">
      <img src="./logo.png" alt="" />
      <strong>{t("app")}</strong>
      {problem ? (
        <>
          <Problem value={problem} />
          <button type="button" onClick={retry}>{t("retry")}</button>
        </>
      ) : (
        <p>{t("loading")}</p>
      )}
    </div>
  );
}

export interface PageProps {
  settings: Settings;
  setSettings: (settings: Settings) => void;
  games: Game[];
  reloadGames: () => Promise<void>;
  openSettings: () => void;
  openLive: () => void;
}

function Shell(props: Omit<PageProps, "openSettings" | "openLive">) {
  const { t } = useText();
  const [page, setPage] = useState<Page>("live");
  const [update, setUpdate] = useState<UpdateNotice | null>(null);
  useEffect(() => {
    void window.taarib.updateNotice().then(setUpdate);
    return window.taarib.onUpdateNotice(setUpdate);
  }, []);
  const pageProps: PageProps = { ...props, openSettings: () => setPage("settings"), openLive: () => setPage("live") };
  return (
    <div className="shell">
      <header className="titlebar" />
      <nav>
        <div className="brand">
          <img src="./logo.png" alt="" />
          <div>
            <strong>{t("app")}</strong>
            <small>{t("tagline")}</small>
          </div>
        </div>
        {NAV.map(({ page: target, label, icon: Icon }) => (
          <button
            key={target}
            type="button"
            aria-current={page === target ? "page" : undefined}
            onClick={() => setPage(target)}
          >
            <Icon size={20} aria-hidden /> {t(label)}
            {target === "about" && update && <i className="dot" role="img" aria-label={t("update_available")} />}
          </button>
        ))}
      </nav>
      <main>
        {update && !update.dismissed && page !== "about" && (
          <div className="notice update" role="status">
            <span><Download size={20} aria-hidden /> {t("update_banner", { version: update.release.version })}</span>
            <div className="actions">
              <button
                type="button"
                className="primary"
                onClick={() => {
                  setPage("about");
                  window.taarib.updateLater(); // seen, so it need not come back
                  // Without an installer this would open the browser, which About explains first.
                  if (update.release.installer) window.taarib.downloadUpdate();
                }}
              >
                {t("update_now")}
              </button>
              <button type="button" className="quiet" onClick={() => window.taarib.updateLater()}>
                {t("update_later")}
              </button>
            </div>
          </div>
        )}
        {/* Stays mounted so typed text and results survive a trip to another page. */}
        <div hidden={page !== "translate"}>
          <TranslatePage {...pageProps} />
        </div>
        <div hidden={page !== "files"}>
          <FilesPage {...pageProps} shown={page === "files"} />
        </div>
        <div hidden={page !== "about"}>
          <AboutPage />
        </div>
        {page === "live" && <LivePage {...pageProps} />}
        {page === "glossary" && <GlossaryPage {...pageProps} />}
        {page === "settings" && <SettingsPage {...pageProps} />}
      </main>
    </div>
  );
}
