import { existsSync, renameSync, rmdirSync } from "node:fs";
import { join } from "node:path";

const DATABASE = "taarib.db";

/**
 * %APPDATA%\Dhad. Until version 1.3.1 it was called taarib, after the app's first name, and is renamed
 * here, before anything in it is open. A rename keeps everything or changes nothing. When Windows refuses,
 * because an older Dhad or its installer still runs, this start uses the old folder and the next one tries
 * again, so nobody ever sees an empty app.
 */
export function dataFolder(appData: string, patience = 2000): string {
  const folder = join(appData, "Dhad");
  const old = join(appData, "taarib");
  if (!existsSync(join(old, DATABASE)) || existsSync(join(folder, DATABASE))) return folder;
  for (let waited = 0; ; waited += 200) {
    try {
      if (existsSync(folder)) rmdirSync(folder); // only works when it is empty
      renameSync(old, folder);
      return folder;
    } catch {
      if (waited >= patience) return old;
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 200);
    }
  }
}
