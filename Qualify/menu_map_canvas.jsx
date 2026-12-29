// The only file that knows React Flow (m-25434828). Read only: each edit arrives with its story.
// It keeps no copy of the menu: what it draws comes from the props on every render.
import { useMemo } from "react";
import { Controls, Handle, Position, ReactFlow } from "@xyflow/react";
// `?inline`: the styles travel in this same file, so there is one download that can fail, not two.
import libraryCss from "@xyflow/react/dist/style.css?inline";

const ARIA = {
  "node.a11yDescription.default": "Paso de tu menú.",
  "node.a11yDescription.keyboardDisabled": "Paso de tu menú.",
  "node.a11yDescription.ariaLiveMessage": () => "",
  "edge.a11yDescription.default": "Línea entre dos pasos.",
  "controls.ariaLabel": "Controles del mapa",
  "controls.zoomIn.ariaLabel": "Acercar",
  "controls.zoomOut.ariaLabel": "Alejar",
  "controls.fitView.ariaLabel": "Ver todo el menú",
  "controls.interactive.ariaLabel": "Bloquear el mapa",
  "minimap.ariaLabel": "Vista pequeña del mapa",
  "handle.ariaLabel": "Punto de conexión",
};

// Placeholder until the design system arrives: replace this function (and nothing else).
// `data` is one node of `menu_map_vm.menu_map`, plus `direction`.
function PlainStep({ data, isConnectable }) {
  const down = data.direction === "TB";
  return (
    <div style={{ height: "100%", boxSizing: "border-box", overflow: "hidden", border: "1px solid" }}>
      {/* Without `isConnectable`, `nodesConnectable={false}` is ignored. */}
      <Handle type="target" position={down ? Position.Top : Position.Left} isConnectable={isConnectable} />
      <div>{data.title}</div>
      <div>{data.kindLabel}</div>
      <Handle type="source" position={down ? Position.Bottom : Position.Right} isConnectable={isConnectable} />
    </div>
  );
}
const NODE_TYPES = { step: PlainStep };

export function MenuCanvas({ nodes, edges, direction, stepWidth, stepHeight }) {
  const flowNodes = useMemo(
    () =>
      nodes.map((n) => ({
        id: n.id,
        type: "step",
        position: { x: n.x, y: n.y },
        width: stepWidth,
        height: stepHeight,
        data: { ...n, direction },
        ariaLabel: [...new Set([n.title, n.kindLabel])].join(", "),
        domAttributes: { "aria-roledescription": "paso" },
      })),
    [nodes, direction, stepWidth, stepHeight],
  );
  const flowEdges = useMemo(() => {
    const titles = new Map(nodes.map((n) => [n.id, n.title]));
    return edges.map((e) => ({
      ...e,
      type: direction === "TB" ? "smoothstep" : "default",
      selectable: false, // a selectable line blocks a finger that starts on it
      interactionWidth: 0,
      domAttributes: { "aria-roledescription": "línea" },
      ariaLabel: `De «${titles.get(e.source)}» a «${titles.get(e.target)}»`,
    }));
  }, [nodes, edges, direction]);
  return (
    <div style={{ width: "100%", height: "100%" }}>
      <style>{libraryCss}</style>
      <ReactFlow
        nodes={flowNodes}
        edges={flowEdges}
        nodeTypes={NODE_TYPES}
        nodesDraggable={false} // also stops the arrow keys from moving a step
        nodesConnectable={false}
        edgesFocusable={false}
        deleteKeyCode={null}
        fitView
        fitViewOptions={{ maxZoom: 1 }}
        minZoom={0.1}
        ariaLabelConfig={ARIA}
      >
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
