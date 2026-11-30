export const ENTER_EASE = "cubic-bezier(0.22, 1, 0.36, 1)";
export const MODAL_IN_EASE = "cubic-bezier(0.16, 1, 0.3, 1)";
export const EXIT_EASE = "cubic-bezier(0.32, 0, 0.67, 0)";

export const reducedMotion = () => globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true;

export function animate(node, keyframes, { duration = 240, easing = ENTER_EASE, fill = "both", ...options } = {}) {
  if (reducedMotion() || !node?.animate) return null;
  return node.animate(keyframes, { duration, easing, fill, ...options });
}

export function reveal(node, { direction = 0, distance = 12, duration = 240 } = {}) {
  if (reducedMotion() || !node?.animate) return null;
  for (const running of node.getAnimations?.() || []) running.cancel();
  const from = direction
    ? `translateX(${direction > 0 ? distance : -distance}px)`
    : "translateY(8px) scale(0.996)";
  return node.animate(
    [{ opacity: 0, transform: from }, { opacity: 1, transform: "translate3d(0,0,0) scale(1)" }],
    { duration, easing: ENTER_EASE, fill: "both" },
  );
}

let current = null;
export async function transitionView(update, { direction = 0 } = {}) {
  const dirName = direction > 0 ? "forward" : direction < 0 ? "back" : "fade";
  if (
    !document.startViewTransition ||
    reducedMotion() ||
    document.visibilityState === "hidden" ||
    document.querySelector(".v2-dialog-backdrop")
  ) {
    await update();
    reveal(document.querySelector("#page"), { direction, duration: 250 });
    return;
  }
  current?.skipTransition();
  document.documentElement.dataset.navDir = dirName;
  const transition = document.startViewTransition(update);
  current = transition;
  transition.ready.catch(() => {});
  transition.finished.catch(() => {}).finally(() => {
    if (current === transition) {
      current = null;
      delete document.documentElement.dataset.navDir;
    }
  });
  await transition.updateCallbackDone;
}
