/**
 * Every address and name the About page uses. This is the only file to edit.
 *
 * GITHUB_REPO is "owner/repository", as in https://github.com/owner/repository. While it is a placeholder,
 * the GitHub buttons are off and the update check says so.
 */
export const GITHUB_REPO = "Zaid1xl/dhad";
export const DEVELOPER = { ar: "زيد درويش", en: "Zaid Darweesh" };

export const LINKS = {
  github: `https://github.com/${GITHUB_REPO.split("/")[0]}`,
  star: `https://github.com/${GITHUB_REPO}`,
  issues: `https://github.com/${GITHUB_REPO}/issues/new`,
  website: "https://zaid1xl.com",
  ollama: "https://ollama.com/download/windows",
};
export type Link = keyof typeof LINKS;

export const hasRepo = (repo: string = GITHUB_REPO): boolean =>
  /^[\w.-]+\/[\w.-]+$/.test(repo) && !/YOUR_/.test(repo);
