export const RECOMMENDED_COLOR = "#0f766e";

export const BAND_COLOR = {
  low: "#eab308",
  mid: "#4f46e5",
  high: "#475569",
} as const;

export function stationMarkerImage(fill: string): ImageData {
  const size = 64;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) throw new Error("Station marker requires a canvas.");
  const center = size / 2;
  ctx.clearRect(0, 0, size, size);
  ctx.beginPath();
  ctx.arc(center, center, 31, 0, Math.PI * 2);
  ctx.fillStyle = "#020617";
  ctx.fill();
  ctx.beginPath();
  ctx.arc(center, center, 25, 0, Math.PI * 2);
  ctx.fillStyle = fill;
  ctx.fill();
  ctx.lineWidth = 3;
  ctx.strokeStyle = "#f8fafc";
  ctx.stroke();
  drawPump(ctx, center, center + 1, fill);
  return ctx.getImageData(0, 0, size, size);
}

function drawPump(ctx: CanvasRenderingContext2D, cx: number, cy: number, windowColor: string) {
  ctx.save();
  ctx.translate(cx, cy);
  ctx.fillStyle = "#ffffff";
  ctx.strokeStyle = "#ffffff";
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.beginPath();
  ctx.roundRect(-9, -13, 15, 24, 2);
  ctx.fill();
  ctx.fillStyle = windowColor;
  ctx.fillRect(-6, -10, 9, 6);
  ctx.lineWidth = 2.8;
  ctx.beginPath();
  ctx.moveTo(6, -8);
  ctx.bezierCurveTo(16, -8, 16, 4, 8, 7);
  ctx.stroke();
  ctx.beginPath();
  ctx.arc(7.2, 8.2, 2.1, 0, Math.PI * 2);
  ctx.fillStyle = "#ffffff";
  ctx.fill();
  ctx.restore();
}

export function pumpIconSvg(size: number): SVGSVGElement {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(size));
  svg.setAttribute("aria-hidden", "true");
  const body = document.createElementNS("http://www.w3.org/2000/svg", "rect");
  body.setAttribute("x", "4");
  body.setAttribute("y", "3");
  body.setAttribute("width", "11");
  body.setAttribute("height", "17");
  body.setAttribute("rx", "1.4");
  body.setAttribute("fill", "#ffffff");
  const screen = document.createElementNS("http://www.w3.org/2000/svg", "rect");
  screen.setAttribute("x", "6");
  screen.setAttribute("y", "5");
  screen.setAttribute("width", "7");
  screen.setAttribute("height", "4.5");
  screen.setAttribute("rx", "0.6");
  screen.setAttribute("fill", RECOMMENDED_COLOR);
  const hose = document.createElementNS("http://www.w3.org/2000/svg", "path");
  hose.setAttribute("d", "M15 6.5c4.2 0 6 2.4 6 5.2 0 2-1.4 3.4-3.2 3.4");
  hose.setAttribute("fill", "none");
  hose.setAttribute("stroke", "#ffffff");
  hose.setAttribute("stroke-width", "1.8");
  hose.setAttribute("stroke-linecap", "round");
  const nozzle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
  nozzle.setAttribute("cx", "17.2");
  nozzle.setAttribute("cy", "16.2");
  nozzle.setAttribute("r", "1.3");
  nozzle.setAttribute("fill", "#ffffff");
  svg.append(body, screen, hose, nozzle);
  return svg;
}
