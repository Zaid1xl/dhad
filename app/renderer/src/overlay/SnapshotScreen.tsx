import { useLayoutEffect, useRef, useState } from "react";
import type { Block, BlockResult, LiveSettings } from "../../../shared";
import { useText } from "../strings";
import type { ScreenState } from "./main";

const SMALLEST = 11;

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

  // Starts at the size of the original and shrinks until the Arabic fits its box.
  useLayoutEffect(() => {
    const fit = () => {
      const patch = element.current;
      if (!patch || !done) return;
      let size = Math.max(SMALLEST, block.line_height * innerHeight * 0.68);
      patch.style.fontSize = `${size}px`;
      while (size > SMALLEST && (patch.scrollHeight > patch.clientHeight || patch.scrollWidth > patch.clientWidth)) {
        size = Math.max(SMALLEST, size - 1);
        patch.style.fontSize = `${size}px`;
      }
      // Still too long at the smallest readable size: let the box grow downwards.
      patch.style.height = patch.scrollHeight > patch.clientHeight ? "auto" : `${height * 100}%`;
    };
    fit();
    void document.fonts.ready.then(fit);
    addEventListener("resize", fit);
    return () => removeEventListener("resize", fit);
  }, [block, done, height]);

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
