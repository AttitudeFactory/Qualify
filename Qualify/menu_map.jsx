// The part of the menu map that travels with the page (m-25434828): it downloads the drawing
// on mount and shows the same notice for both failures, the download and the drawing. Only the
// browser knows its width: it asks for the picture of a phone under `lg` (m-25434831), and draws
// when that picture is here.
import { createElement as h, useEffect, useRef, useState } from "react";
import { ErrorBoundary } from "react-error-boundary";

const WIDE = "(min-width: 80em)"; // the `lg` of Reflex

function Notice({ onFail, onRetry }) {
  useEffect(() => onFail?.(), []);
  return h(
    "div",
    { role: "alert", style: { display: "grid", gap: 12, justifyItems: "start" } },
    h("p", { className: "rt-Text rt-r-size-2" }, "No pudimos mostrar el mapa. Tus cambios siguen aquí: puedes seguir editando tu menú abajo."),
    // The theme's own classes: this file travels with the page, without its components.
    h(
      "button",
      {
        type: "button",
        onClick: onRetry,
        className: "rt-reset rt-BaseButton rt-Button rt-r-size-2 rt-variant-soft",
        "data-accent-color": "gray",
        style: { minHeight: 44 },
      },
      "Intentar de nuevo",
    ),
  );
}

// Mounted with the drawing: tells of a recovery, and takes the focus the button had.
function Drawn({ failed, onReady, children }) {
  const box = useRef(null);
  useEffect(() => {
    if (!failed.current) return;
    failed.current = false;
    if (document.activeElement === document.body) box.current?.focus({ preventScroll: true });
    onReady?.();
  }, []);
  return h("div", { ref: box, tabIndex: -1, style: { height: "100%", outline: "none" } }, children);
}

export function MenuMap({ onFail, onReady, onWidth, ...props }) {
  const [Canvas, setCanvas] = useState(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [phone, setPhone] = useState(null); // not measured yet
  const hadFailed = useRef(false);

  useEffect(() => {
    const media = window.matchMedia(WIDE);
    const check = () => setPhone(!media.matches);
    check();
    media.addEventListener("change", check);
    return () => media.removeEventListener("change", check);
  }, []);

  const drawn = props.picture?.direction === "TB";
  useEffect(() => {
    if (phone !== null && phone !== drawn) onWidth?.(phone);
  }, [phone, drawn]);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const mod = await import("./menu_map_canvas.jsx");
        if (!alive) return;
        setCanvas(() => mod.MenuCanvas);
        setFailed(false);
      } catch (error) {
        console.error("menu map: download", error);
        if (alive) setFailed(true); // the notice stays, with the focus, while it tries again
      }
    })();
    return () => {
      alive = false;
    };
  }, [attempt]);

  const fail = () => {
    hadFailed.current = true;
    onFail?.();
  };
  if (failed) return h(Notice, { onFail: fail, onRetry: () => setAttempt((n) => n + 1) });
  if (!Canvas || phone !== drawn) return h("p", { role: "status" }, "Abriendo tu mapa…");
  return h(
    ErrorBoundary,
    {
      fallbackRender: ({ resetErrorBoundary }) =>
        h(Notice, { onFail: fail, onRetry: resetErrorBoundary }),
    },
    h(Drawn, { failed: hadFailed, onReady }, h(Canvas, { key: String(phone), ...props })),
  );
}
