import { ArrowLeft, ArrowRight, FolderOpen } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../../api";
import type { PageProps } from "../../App";
import { toProblem, useText } from "../../strings";
import { ConfirmDialog, PageHead, Problem, type ProblemInfo } from "../../ui";
import { FontsTab } from "./FontsTab";
import { InstallTab } from "./InstallTab";
import { TextTab } from "./TextTab";
import type { Job, Project, ProjectSummary } from "./types";

type Tab = "text" | "fonts" | "install";

/** `shown` is false while another page is open. Everything here stays as the user left it. */
export function FilesPage(props: PageProps & { shown: boolean }) {
  const [project, setProject] = useState<Project | null>(null);
  return project ? (
    <ProjectView
      key={project.id}
      {...props}
      project={project}
      setProject={setProject}
    />
  ) : (
    <Home {...props} open={setProject} />
  );
}

function Home(props: PageProps & { shown: boolean; open: (project: Project) => void }) {
  const { t, n } = useText();
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [problem, setProblem] = useState<ProblemInfo | null>(null);
  const [busy, setBusy] = useState(false);
  const [leaving, setLeaving] = useState<ProjectSummary | null>(null);

  const attempt = useCallback(async (action: () => Promise<void>) => {
    setBusy(true);
    try {
      await action();
      setProblem(null);
    } catch (error) {
      setProblem(toProblem(error));
    } finally {
      setBusy(false);
    }
  }, []);
  const load = useCallback(
    () => attempt(async () => setProjects(await api<ProjectSummary[]>("GET", "/files/projects"))),
    [attempt],
  );
  useEffect(() => {
    if (props.shown) void load();
  }, [props.shown, load]);

  const choose = (kind: "folder" | "file") =>
    attempt(async () => {
      const path = await window.taarib.pick(kind);
      if (path) props.open(await api<Project>("POST", `/files/${kind}`, { path }));
    });

  return (
    <>
      <PageHead title={t("nav_files")} settings={props.settings} onOpen={props.openSettings} />
      <section className="card">
        <p className="lead">{t("files_intro")}</p>
        <div className="actions">
          <button type="button" className="primary big" disabled={busy} onClick={() => void choose("folder")}>
            <FolderOpen size={20} aria-hidden /> {t("files_open_folder")}
          </button>
          <button type="button" disabled={busy} onClick={() => void choose("file")}>{t("files_open_file")}</button>
        </div>
      </section>
      <Problem value={problem} />
      {projects.length > 0 && (
        <>
          <h2>{t("files_recent")}</h2>
          <ul className="list">
            {projects.map((project) => (
              <li key={project.id}>
                <div>
                  <strong><bdi>{project.name}</bdi></strong>
                  <small dir="ltr">{project.folder}</small>
                  {!project.exists ? (
                    <small className="status error">{t("error_folder_missing")}</small>
                  ) : project.strings > 0 && (
                    <small>{t("files_done", { done: n(project.done), total: n(project.strings) })}</small>
                  )}
                </div>
                <div className="actions">
                  <button
                    type="button"
                    onClick={() =>
                      void attempt(async () =>
                        props.open(await api<Project>("GET", `/files/projects/${project.id}`)),
                      )
                    }
                  >
                    {t("open")}
                  </button>
                  <button type="button" className="quiet" disabled={busy} onClick={() => setLeaving(project)}>
                    {t("files_forget")}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
      {leaving && (
        <Forget
          project={leaving}
          onClose={() => setLeaving(null)}
          onConfirm={(translations) =>
            void attempt(async () => {
              await api("DELETE", `/files/projects/${leaving.id}?forget=${translations}`);
              setProjects(await api<ProjectSummary[]>("GET", "/files/projects"));
            })
          }
        />
      )}
    </>
  );
}

function Forget(props: { project: ProjectSummary; onConfirm: (translations: boolean) => void; onClose: () => void }) {
  const { t } = useText();
  const [translations, setTranslations] = useState(false);
  return (
    <ConfirmDialog
      title={t("files_forget_title", { name: props.project.name })}
      action={t("remove")}
      onConfirm={() => props.onConfirm(translations)}
      onClose={props.onClose}
    >
      <p>{t("files_forget_text")}</p>
      <label className="check">
        <input type="checkbox" checked={translations} onChange={(e) => setTranslations(e.target.checked)} />
        {t("files_forget_translations")}
      </label>
      <small>{t("files_forget_kept")}</small>
    </ConfirmDialog>
  );
}

function ProjectView(
  props: PageProps & {
    shown: boolean;
    project: Project;
    setProject: (project: Project | null) => void;
  },
) {
  const { t, language } = useText();
  const { project, setProject, shown } = props;
  const [tab, setTab] = useState<Tab>("text");
  const [job, setJob] = useState<Job | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<ProblemInfo | null>(null);
  const path = `/files/projects/${project.id}`;
  const running = job?.status === "running";

  const reload = useCallback(async () => setProject(await api<Project>("GET", path)), [path, setProject]);

  const act = useCallback(
    async (action: () => Promise<void>) => {
      setBusy(true);
      setProblem(null);
      try {
        await action();
        await reload();
      } catch (error) {
        setProblem(toProblem(error));
      } finally {
        setBusy(false);
      }
    },
    [reload],
  );

  // The game's files may change while another page or program is in front.
  useEffect(() => {
    if (!shown) return;
    const refresh = () => void reload().catch(() => {});
    refresh();
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [shown, reload]);

  // A batch goes on when the user leaves, so look for one when they come back.
  const check = useCallback(async () => {
    const now = await api<Job | null>("GET", "/files/job");
    setJob(now?.project_id === project.id ? now : null);
    return now;
  }, [project.id]);
  useEffect(() => void check().catch(() => {}), [check]);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => {
      void check()
        .then((now) => (now?.status === "running" ? undefined : reload()))
        .catch(() => {});
    }, 700);
    return () => clearInterval(timer);
  }, [running, check, reload]);

  const Back = language === "ar" ? ArrowRight : ArrowLeft;
  return (
    <>
      <button type="button" className="quiet back" onClick={() => setProject(null)}>
        <Back size={18} aria-hidden /> {t("files_all")}
      </button>
      <PageHead
        title={project.name}
        settings={props.settings}
        activity={running ? "translating_now" : undefined}
        onOpen={props.openSettings}
      />
      {!project.exists && <Problem value={{ code: "folder_missing", message: project.folder }} />}
      <div className="switch">
        {(["text", "fonts", "install"] as const).map((name) => (
          <button key={name} type="button" aria-pressed={tab === name} onClick={() => setTab(name)}>
            {t(`files_tab_${name}`)}
          </button>
        ))}
      </div>
      <Problem value={problem} />
      {tab === "text" && (
        <TextTab
          {...{ project, busy, act, job }}
          settings={props.settings}
          setSettings={props.setSettings}
          games={props.games}
          onStarted={setJob}
          openLive={props.openLive}
        />
      )}
      {tab === "fonts" && <FontsTab {...{ project, busy, act }} />}
      {tab === "install" && <InstallTab {...{ project, act }} busy={busy || running} />}
    </>
  );
}
