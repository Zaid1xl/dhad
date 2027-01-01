import { memo, useRef } from "react";
import type { Label, LiveSettings } from "../../../shared";
import { useFit } from "./fit";

/** Full screen mode: one dark label over each English text. The service sends the whole set again
 * whenever it changes, and labels that stay keep their id, so only new ones are drawn. */
export function Labels({ labels, look }: { labels: Label[]; look: LiveSettings }) {
  return labels.map((label) => <Pill key={label.id} label={label} look={look} />);
}

const Pill = memo(
  function Pill({ label, look }: { label: Label; look: LiveSettings }) {
    const element = useRef<HTMLParagraphElement>(null);
    const [x, y, width, height] = label.box;
    useFit(element, label.line_height, height, label.text);
    return (
      <p
        ref={element}
        className="pill"
        dir="rtl"
        lang="ar"
        style={{
          left: `${x * 100}%`,
          top: `${y * 100}%`,
          width: `${width * 100}%`,
          height: `${height * 100}%`,
          fontFamily: `"${look.font}", "IBM Plex Sans Arabic", "Segoe UI", sans-serif`,
          background: `rgb(8 16 20 / ${look.opacity}%)`,
        }}
      >
        {label.text}
      </p>
    );
  },
  (old, now) =>
    old.look === now.look && old.label.text === now.label.text && old.label.box.join() === now.label.box.join(),
);
