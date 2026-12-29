// The part of the menu map that travels with the page (m-25434828): it downloads the drawing
// on mount and shows the same notice for both failures, the download and the drawing.
import { createElement as h, useEffect, useState } from "react";
import { ErrorBoundary } from "react-error-boundary";

function Notice({ onRetry }) {
  return h(
    "div",
    { role: "alert" },
    h("p", null, "No pudimos mostrar el mapa. Tus cambios siguen aquí: puedes continuar en la lista."),
    // Outlined: the theme's reset would leave it looking like plain text.
    h(
      "button",
      { type: "button", onClick: onRetry, style: { minHeight: 44, padding: "0 16px", border: "1px solid" } },
      "Intentar de nuevo",
    ),
  );
}

export function MenuMap(props) {
  const [Canvas, setCanvas] = useState(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let alive = true;
    setFailed(false);
    (async () => {
      try {
        const mod = await import("./menu_map_canvas.jsx");
        if (alive) setCanvas(() => mod.MenuCanvas);
      } catch (error) {
        console.error("menu map: download", error);
        if (alive) setFailed(true);
      }
    })();
    return () => {
      alive = false;
    };
  }, [attempt]);

  if (failed) return h(Notice, { onRetry: () => setAttempt((n) => n + 1) });
  if (!Canvas) return h("p", { role: "status" }, "Abriendo tu mapa…");
  return h(
    ErrorBoundary,
    { fallbackRender: ({ resetErrorBoundary }) => h(Notice, { onRetry: resetErrorBoundary }) },
    h(Canvas, props),
  );
}
