import { useEffect, useMemo, useRef } from "react";
import { hourMs, metricHistory, type Metric, type Overview } from "./overview-data";

export function Sparkline({ report, metric, title }: {
  report?: Overview; metric: Metric; title: string;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const segments = useMemo(() => metricHistory(report, metric), [report, metric]);
  const count = segments.reduce((total, segment) => total + segment.length, 0);
  const smooth = metric === "active_calls";

  useEffect(() => {
    const element = canvas.current;
    const context = element?.getContext("2d");
    if (!element || !context) return;
    const node = element;
    const drawing = context;
    const scale = segments.reduce((max, segment) =>
      segment.reduce((largest, point) => Math.max(largest, point.value), max), 1);

    function paint() {
      const { width, height } = node.getBoundingClientRect();
      if (width <= 4 || height <= 8) return;
      const ratio = window.devicePixelRatio || 1;
      node.width = Math.round(width * ratio);
      node.height = Math.round(height * ratio);
      drawing.scale(ratio, ratio);
      const style = getComputedStyle(node);
      const line = style.color;
      const baseline = height - 4;
      const x = (offset: number) => 2 + offset / hourMs * (width - 4);
      const y = (value: number) => baseline - value / scale * (height - 8);

      drawing.strokeStyle = style.getPropertyValue("--line").trim() || line;
      drawing.setLineDash([2, 3]);
      drawing.beginPath();
      drawing.moveTo(0, baseline);
      drawing.lineTo(width, baseline);
      drawing.stroke();
      drawing.setLineDash([]);
      drawing.strokeStyle = line;
      drawing.fillStyle = line;
      drawing.lineWidth = 1.5;
      drawing.lineJoin = "round";
      drawing.lineCap = "round";

      type Sample = (typeof segments)[number][number];
      function connect(from: Sample, to: Sample) {
        const endX = x(to.offset);
        const endY = y(to.value);
        if (smooth) {
          const middleX = (x(from.offset) + endX) / 2;
          drawing.bezierCurveTo(middleX, y(from.value), middleX, endY, endX, endY);
        } else {
          drawing.lineTo(endX, endY);
        }
      }

      if (smooth && segments.length > 1) {
        drawing.save();
        drawing.globalAlpha = 0.5;
        drawing.setLineDash([3, 3]);
        drawing.beginPath();
        for (const [index, segment] of segments.entries()) {
          const previous = segments[index - 1]?.at(-1);
          if (!previous) continue;
          drawing.moveTo(x(previous.offset), y(previous.value));
          connect(previous, segment[0]);
        }
        drawing.stroke();
        drawing.restore();
      }

      for (const segment of segments) {
        drawing.beginPath();
        const first = segment[0];
        if (segment.length === 1) {
          drawing.arc(x(first.offset), y(first.value), 1.75, 0, 2 * Math.PI);
          drawing.fill();
          continue;
        }
        drawing.moveTo(x(first.offset), y(first.value));
        for (let index = 1; index < segment.length; index++) {
          connect(segment[index - 1], segment[index]);
        }
        drawing.stroke();
      }
    }

    const resize = new ResizeObserver(paint);
    resize.observe(node);
    const theme = new MutationObserver(paint);
    const root = node.closest(".console-v2");
    if (root) theme.observe(root, { attributes: true, attributeFilter: ["data-theme"] });
    paint();
    return () => { resize.disconnect(); theme.disconnect(); };
  }, [segments, smooth]);

  return <canvas className="v2-overview-spark" ref={canvas} role="img"
    aria-label={`${title} na última hora. ${count ? `${count} ${count === 1 ? "amostra" : "amostras"}${segments.length > 1 ? `, com interrupções na série${smooth ? " indicadas por linhas tracejadas" : ""}` : ""}.` : "Sem amostras."}`} />;
}
