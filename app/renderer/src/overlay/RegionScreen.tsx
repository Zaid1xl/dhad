import { type PointerEvent, useEffect, useState } from "react";
import type { Rect } from "../../../shared";
import { useText } from "../strings";
import type { ScreenState } from "./main";

const MIN = 0.01;
const part = (value: number, whole: number) => Math.max(0, Math.min(1, value / whole));

export function RegionScreen({ region: picture }: ScreenState) {
  const { t } = useText();
  const [drawn, setDrawn] = useState<Rect | null>(null);
  const [from, setFrom] = useState<[number, number] | null>(null);
  const box = drawn ?? picture?.region;
  const valid = Boolean(box && box[2] >= MIN && box[3] >= MIN);

  useEffect(() => {
    const press = (event: KeyboardEvent) => {
      if (event.key === "Escape") window.overlay.done(null);
      if (event.key === "Enter" && valid) window.overlay.done(box!);
    };
    addEventListener("keydown", press);
    return () => removeEventListener("keydown", press);
  }, [box, valid]);

  if (!picture || !box) return null;
  const at = (event: PointerEvent): [number, number] => [
    part(event.clientX, innerWidth),
    part(event.clientY, innerHeight),
  ];
  const [x, y, width, height] = box;
  return (
    <div
      className="region"
      style={{ backgroundImage: `url(${picture.image})` }}
      onPointerDown={(event) => {
        event.currentTarget.setPointerCapture(event.pointerId);
        setFrom(at(event));
      }}
      onPointerMove={(event) => {
        if (!from) return;
        const [px, py] = at(event);
        setDrawn([
          Math.min(from[0], px),
          Math.min(from[1], py),
          Math.abs(px - from[0]),
          Math.abs(py - from[1]),
        ]);
      }}
      onPointerUp={() => {
        setFrom(null);
        if (!valid) setDrawn(null); // a click, not a drag
      }}
    >
      <div
        className="frame"
        style={{ left: `${x * 100}%`, top: `${y * 100}%`, width: `${width * 100}%`, height: `${height * 100}%` }}
      />
      {/* Opposite the box, so the buttons never cover it. */}
      <div
        className="bar"
        style={y + height / 2 > 0.5 ? { top: 24 } : { bottom: 24 }}
        onPointerDown={(event) => event.stopPropagation()}
      >
        <span>{t("region_help")}</span>
        <button type="button" className="primary" disabled={!valid} onClick={() => window.overlay.done(box)}>
          {t("region_save")} <kbd>Enter</kbd>
        </button>
        <button type="button" onClick={() => window.overlay.done(null)}>
          {t("cancel")} <kbd>Esc</kbd>
        </button>
      </div>
    </div>
  );
}
