/** True for models that take most of a graphics card's memory, going by the size in the name. */
export function isHeavy(model: string): boolean {
  const sizes = [...model.toLowerCase().matchAll(/(?<![\w.])(?:\d+x)?(\d+(?:\.\d+)?)b(?![a-z])/g)];
  return sizes.some((size) => Number(size[1]) >= 7);
}
