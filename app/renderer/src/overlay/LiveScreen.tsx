import { useLayoutEffect, useRef } from "react";
import { useText } from "../strings";
import { Labels } from "./Labels";
import type { ScreenState } from "./main";

const EDGE = 8;

export function LiveScreen({ look, line, labels, labelError, busy }: ScreenState) {
  const { problem } = useText();
  const panel = useRef<HTMLParagraphElement>(null);

  // Placed after layout, because the position depends on how tall the Arabic turned out.
  useLayoutEffect(() => {
    const place = () => {
      const element = panel.current;
      if (!element || !line || !look) return;
      const [x, y, width, height] = line.box;
      const { innerWidth: w, innerHeight: h } = window;
      const over = look.position === "over";
      element.style.minWidth = over ? `${width * w + 2 * EDGE}px` : "0";
      element.style.minHeight = over ? `${height * h + 2 * EDGE}px` : "0";
      const { offsetWidth, offsetHeight } = element;
      const top = {
        over: (y + height / 2) * h - offsetHeight / 2,
        above: y * h - offsetHeight - EDGE,
        below: (y + height) * h + EDGE,
      }[look.position];
      const left = (x + width / 2) * w - offsetWidth / 2;
      element.style.left = `${Math.max(EDGE, Math.min(left, w - offsetWidth - EDGE))}px`;
      element.style.top = `${Math.max(EDGE, Math.min(top, h - offsetHeight - EDGE))}px`;
    };
    place();
    void document.fonts.ready.then(place);
    addEventListener("resize", place);
    return () => removeEventListener("resize", place);
  }, [line, look]);

  return (
    <>
      {line && look && (
        <p
          ref={panel}
          className={line.error ? "line failed" : "line"}
          dir="auto"
          style={{
            fontFamily: `"${look.font}", "IBM Plex Sans Arabic", "Segoe UI", sans-serif`,
            fontSize: line.error ? 18 : look.size,
            background: `rgb(8 16 20 / ${look.opacity}%)`,
          }}
        >
          {line.error ? problem(line.error) : line.text}
        </p>
      )}
      {look && <Labels labels={labels} look={look} />}
      {labelError && <p className="note" dir="auto">{problem(labelError)}</p>}
      {busy && <i className="busy" />}
    </>
  );
}
