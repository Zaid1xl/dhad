import type { Found, FontFile } from "./types";

/** Files with failed strings first, then in the order they came. */
export function failedFirst<T extends { errors: number }>(files: T[]): T[] {
  return [...files.filter((f) => f.errors > 0), ...files.filter((f) => f.errors === 0)];
}

export const allChosen = (chosen: ReadonlySet<string>, files: Pick<Found, "path">[]) =>
  files.every((f) => chosen.has(f.path));

/** What the button over a list does: chooses all of its files, or none once all are chosen. */
export function toggleAll(chosen: ReadonlySet<string>, files: Pick<Found, "path">[]): Set<string> {
  const next = new Set(chosen);
  const add = !allChosen(chosen, files);
  for (const { path } of files) {
    if (add) next.add(path);
    else next.delete(path);
  }
  return next;
}

/** Shows the start of the page that holds `inside`, at once. */
export function toTop(inside: Pick<Element, "closest"> | null): void {
  inside?.closest("main")?.scrollTo({ top: 0, behavior: "instant" });
}

/** A path in parts that stay whole, so that a long one wraps after a slash and never inside a word.
 *  `archive` is the Unreal archive that holds the file. */
export function pathParts(path: string): { parts: string[]; archive: string | null } {
  const [file, inner] = path.split("|");
  // Spaces in a name, as in "(GAME PREVIEW) a.xml", are no place to wrap either.
  const parts = (inner ?? file).split(/(?<=\/)/).map((part) => (part.length < 40 ? part.replaceAll(" ", "\u00a0") : part));
  return { parts, archive: inner === undefined ? null : file.split("/").pop()! };
}

/** The fonts to replace unless the user says otherwise. Fonts for other scripts are left alone, as games
 *  take symbols from them, unless the game has nothing else. */
export function suggestedFonts(fonts: FontFile[]): Set<string> {
  const lacking = fonts.filter((f) => !f.arabic && !f.error);
  const suggested = lacking.filter((f) => f.suggested);
  const any = fonts.some((f) => f.arabic && f.state === "applied");
  return new Set((suggested.length > 0 || any ? suggested : lacking).map((f) => f.path));
}

/** Chooses or leaves out a font, along with those that must change together with it. */
export function toggleFont(chosen: ReadonlySet<string>, fonts: FontFile[], path: string): Set<string> {
  const group = new Set([path]);
  for (const member of group) for (const other of fonts.find((f) => f.path === member)?.linked ?? []) group.add(other);
  const next = new Set(chosen);
  for (const member of group) {
    if (chosen.has(path)) next.delete(member);
    else next.add(member);
  }
  return next;
}
