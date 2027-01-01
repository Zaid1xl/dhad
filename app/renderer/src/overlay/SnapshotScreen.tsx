import { useRef, useState } from "react";
import type { Block, BlockResult, LiveSettings } from "../../../shared";
import { useText } from "../strings";
import { useFit } from "./fit";
import type { ScreenState } from "./main";

export function SnapshotScreen({ look, blocks, results, failed }: ScreenState) {
  const { t, problem } = useText();
  const errors = results?.filter((r) => r.error) ?? [];
  const message = failed ?? (errors.length ? errors[0].error!.code : null);
  return (
    <>
      {blocks?.map((block, i) => (
        <Patch key={i} block={block} result={results?.[i]} waiting={!results && !failed} look={look!} />
      ))}
      <div className="bar" role="status" style={{ top: 16 }}>
        <span>{message ? problem(message) : results ? t("snapshot_help") : t("snapshot_busy")}</span>
        <button type="button" onClick={() => window.overlay.done(null)}>
          {t("close")} <kbd>Esc</kbd>
        </button>
      </div>
    </>
  );
}

/** One translated text, covering its original. A click lifts it to show what is underneath. */
function Patch(props: { block: Block; result?: BlockResult; waiting: boolean; look: LiveSettings }) {
  const { block, result, waiting, look } = props;
  const element = useRef<HTMLButtonElement>(null);
  const [lifted, setLifted] = useState(false);
  const [x, y, width, height] = block.box;
  const done = result && (result.status === "translated" || result.status === "cached");

  useFit(element, block.line_height, height, done ? result.text : undefined);

  if (!waiting && !done) return null; // numbers and failed lines keep their original
  return (
    <button
      ref={element}
      type="button"
      dir="rtl"
      className={`patch ${waiting ? "waiting" : ""} ${lifted ? "lifted" : ""}`}
      style={{
        left: `${x * 100}%`,
        top: `${y * 100}%`,
        width: `${width * 100}%`,
        height: `${height * 100}%`,
        // Single lines keep the original's left edge, so columns of menu entries stay straight.
        textAlign: height < 1.6 * block.line_height ? "left" : "start",
        fontFamily: `"${look.font}", "IBM Plex Sans Arabic", "Segoe UI", sans-serif`,
        ...(done && { background: block.back, color: block.ink }),
      }}
      onClick={() => setLifted(!lifted)}
    >
      <span>{done && result.text}</span>
    </button>
  );
}
