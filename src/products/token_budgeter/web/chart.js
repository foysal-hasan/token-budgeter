import { el } from "/static/common.js";

const HEIGHT = 200, LEFT = 60, RIGHT = 14, TOP = 12, BOTTOM = 26;

function svg(tag, attributes, text = "") {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.textContent = text;
  return node;
}

/** One line for spend per day. Point at it, or use the arrow keys, to read a day. */
export function dailyChart(days, money, width) {
  const costs = days.map((d) => Number(d.cost)), top = Math.max(...costs) || 1;
  const x = (i) => LEFT + (days.length > 1 ? i / (days.length - 1) : 0.5) * (width - LEFT - RIGHT);
  const y = (cost) => TOP + (1 - cost / top) * (HEIGHT - TOP - BOTTOM);
  const picture = svg("svg", { viewBox: `0 0 ${width} ${HEIGHT}`, role: "img", tabindex: 0, "aria-label": `Known cost per day, from ${days[0].day} to ${days.at(-1).day}. The highest day cost ${money(top)}. The table below has every day.` });
  for (const part of [0, 0.5, 1]) picture.append(svg("line", { class: "grid", x1: LEFT, x2: width - RIGHT, y1: y(top * part), y2: y(top * part) }), svg("text", { x: LEFT - 8, y: y(top * part) + 4, "text-anchor": "end" }, money(top * part)));
  picture.append(svg("text", { x: LEFT, y: HEIGHT - 6 }, days[0].day), svg("text", { x: width - RIGHT, y: HEIGHT - 6, "text-anchor": "end" }, days.length > 1 ? days.at(-1).day : ""));
  picture.append(svg("polyline", { class: "line", points: costs.map((c, i) => `${x(i)},${y(c)}`).join(" ") }));
  const guide = svg("line", { class: "guide", y1: TOP, y2: HEIGHT - BOTTOM }), dot = svg("circle", { r: 5 }), mark = svg("g", { visibility: "hidden" });
  mark.append(guide, dot); picture.append(mark);
  const tip = el("div", { className: "tip", hidden: true }), box = el("div", { className: "chart" }, picture, tip);
  let at = days.length - 1;
  const show = (i) => {
    at = Math.max(0, Math.min(days.length - 1, i));
    guide.setAttribute("x1", x(at)); guide.setAttribute("x2", x(at)); dot.setAttribute("cx", x(at)); dot.setAttribute("cy", y(costs[at]));
    mark.setAttribute("visibility", "visible"); tip.hidden = false; tip.textContent = `${days[at].day}: ${money(costs[at])}`;
    const scale = box.clientWidth / width;
    tip.style.left = `${Math.max(0, Math.min(box.clientWidth - tip.offsetWidth, x(at) * scale - tip.offsetWidth / 2))}px`;
  };
  const hide = () => { mark.setAttribute("visibility", "hidden"); tip.hidden = true; };
  picture.onpointermove = (e) => { const r = picture.getBoundingClientRect(); show(Math.round((((e.clientX - r.left) / r.width) * width - LEFT) / (width - LEFT - RIGHT) * (days.length - 1))); };
  picture.onpointerleave = hide; picture.onblur = hide; picture.onfocus = () => show(at);
  picture.onkeydown = (e) => { const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (step) { e.preventDefault(); show(at + step); } };
  return box;
}
