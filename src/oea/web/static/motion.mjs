export const ENTER_EASE = "cubic-bezier(0.22, 1, 0.36, 1)";
export const MODAL_IN_EASE = "cubic-bezier(0.16, 1, 0.3, 1)";
export const EXIT_EASE = "cubic-bezier(0.32, 0, 0.67, 0)";

export const reducedMotion = () => globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true;

export function animate(node, keyframes, { duration = 150, easing = ENTER_EASE, fill = "both", ...options } = {}) {
  if (reducedMotion() || !node?.animate) return null;
  return node.animate(keyframes, { duration, easing, fill, ...options });
}

export function reveal(node, { direction = 0, distance = 5, duration = 150 } = {}) {
  if (reducedMotion() || !node?.animate) return null;
  return animate(node,
    [{ opacity:.64, transform:direction ? `translateX(${Math.sign(direction)*Math.min(distance,6)}px)` : "translateY(4px)" },
     { opacity:1, transform:"translate(0)" }],
    {duration:Math.min(duration,160), fill:"none"});
}

export function messageArrived(node) {
  if(node)animate(node,[{opacity:.48,transform:"translateY(4px)"},{opacity:1,transform:"translateY(0)"}],
    {duration:130,fill:"none"});
}

export async function transitionView(update, {direction = 0} = {}) {
  // Never hold a full-page snapshot while the destination waits for a network request.
  const ready=update();
  if(document.visibilityState!=="hidden")reveal(document.querySelector("#page"),{direction,duration:140});
  await ready;
}
