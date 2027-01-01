import { type RefObject, useLayoutEffect } from "react";

const SMALLEST = 11;

/** Starts at the size of the original text and shrinks until the Arabic fits `element`. */
export function useFit(element: RefObject<HTMLElement | null>, lineHeight: number, height: number, text: string | undefined) {
  useLayoutEffect(() => {
    const fit = () => {
      const box = element.current;
      if (!box || !text) return;
      let size = Math.max(SMALLEST, lineHeight * innerHeight * 0.68);
      box.style.fontSize = `${size}px`;
      while (size > SMALLEST && (box.scrollHeight > box.clientHeight || box.scrollWidth > box.clientWidth)) {
        size = Math.max(SMALLEST, size - 1);
        box.style.fontSize = `${size}px`;
      }
      // Still too long at the smallest readable size: let the box grow downwards.
      box.style.height = box.scrollHeight > box.clientHeight ? "auto" : `${height * 100}%`;
    };
    fit();
    void document.fonts.ready.then(fit);
    addEventListener("resize", fit);
    return () => removeEventListener("resize", fit);
  }, [element, lineHeight, height, text]);
}
