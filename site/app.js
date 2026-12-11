"use strict";
(() => {
  const MAP = window.MAP;
  const R = MAP.w / (2 * Math.PI);
  const FOCUS = [[92, 25], [128, -11]]; // Southeast Asia, always kept in view
  const NS = "http://www.w3.org/2000/svg";

  const $ = (s) => document.querySelector(s);
  const svg = $("#map"), land = $("#land"), trail = $("#trail"), mapLabel = $("#map-label");
  const header = $("#title"), status = $("#status");
  const card = $("#card"), photo = $("#photo"), photoImg = $("#photo img"), caption = $("#caption");
  const viewer = $("#viewer"), viewerImg = $("#viewer img"), viewerCaption = $("#viewer p");
  const tallScreen = matchMedia("(max-aspect-ratio: 9/10)");
  const calm = matchMedia("(prefers-reduced-motion: reduce)");

  land.querySelector(".shelf").setAttribute("d", MAP.land);
  land.querySelector(".land").setAttribute("d", MAP.land);
  land.querySelector(".borders").setAttribute("d", MAP.borders);

  let posts = [];
  let animate = !calm.matches;

  // Mercator centred on MAP.center, in the same units as map-data.js.
  function project([lon, lat]) {
    const l = ((((lon - MAP.center) % 360) + 540) % 360) - 180;
    const phi = (Math.max(-85, Math.min(85, lat)) * Math.PI) / 180;
    return [(l / 360) * MAP.w, -R * Math.log(Math.tan(Math.PI / 4 + phi / 2))];
  }

  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const f = (v) => Math.round(v * 10) / 10;

  function el(name, attrs, parent) {
    const e = document.createElementNS(NS, name);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    parent.appendChild(e);
    return e;
  }

  // Small deterministic random numbers, so the pen marks look the same on every visit.
  function rng(seed) {
    let a = (seed * 2654435761) >>> 0;
    return () => {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t ^= t + Math.imul(t ^ (t >>> 7), 61 | t);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // A hand-drawn X: two slightly bowed strokes.
  function xPath([x, y], r, rand) {
    const j = () => (rand() - 0.5) * r * 0.28;
    const stroke = (x0, y0, x1, y1) =>
      `M${f(x0)} ${f(y0)}Q${f((x0 + x1) / 2 + j())} ${f((y0 + y1) / 2 + j())} ${f(x1)} ${f(y1)}`;
    return (
      stroke(x - r + j(), y - r + j(), x + r + j(), y + r + j()) +
      stroke(x + r + j(), y - r + j(), x - r + j(), y + r + j())
    );
  }

  // A gently arched line from p to q, trimmed so it stops short of both marks.
  function arc(p, q, gap0, gap1) {
    const dx = q[0] - p[0], dy = q[1] - p[1], len = Math.hypot(dx, dy);
    if (len < gap0 + gap1 + 6) return null;
    let nx = -dy / len, ny = dx / len;
    if (ny > 0 || (ny === 0 && nx > 0)) { nx = -nx; ny = -ny; } // bow upwards
    const bow = Math.min(len * 0.16, 70);
    const c = [(p[0] + q[0]) / 2 + nx * bow, (p[1] + q[1]) / 2 + ny * bow];
    const t0 = gap0 / len, t1 = 1 - gap1 / len;
    const n = Math.max(8, Math.ceil(len / 6));
    let d = "", length = 0, prev = null;
    for (let i = 0; i <= n; i++) {
      const t = t0 + ((t1 - t0) * i) / n, u = 1 - t;
      const pt = [u * u * p[0] + 2 * u * t * c[0] + t * t * q[0], u * u * p[1] + 2 * u * t * c[1] + t * t * q[1]];
      d += (i ? "L" : "M") + f(pt[0]) + " " + f(pt[1]);
      if (prev) length += Math.hypot(pt[0] - prev[0], pt[1] - prev[1]);
      prev = pt;
    }
    return { d, length };
  }

  function bounds(points) {
    const xs = points.map((p) => p[0]), ys = points.map((p) => p[1]);
    return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
  }

  // Scale and centre box (projection units) inside area (pixels).
  function fit(box, area) {
    const s = Math.min((area[2] - area[0]) / (box[2] - box[0]), (area[3] - area[1]) / (box[3] - box[1]));
    const tx = (area[0] + area[2]) / 2 - (s * (box[0] + box[2])) / 2;
    const ty = (area[1] + area[3]) / 2 - (s * (box[1] + box[3])) / 2;
    return { s, tx, ty, at: ([x, y]) => [tx + s * x, ty + s * y] };
  }

  function lastSeen(p) {
    const d = new Date(p.date + "T12:00:00Z");
    const thisYear = d.getUTCFullYear() === new Date().getFullYear();
    const date = d.toLocaleDateString("en-GB", {
      day: "numeric", month: "long", year: thisYear ? undefined : "numeric", timeZone: "UTC",
    });
    return `Last seen${p.where ? " " + p.where : ""} on ${date}.`;
  }

  function sizePhoto(p, tall, vw, vh, m, scale = 1) {
    const frame = 14;
    const maxW = (tall ? Math.min((vw - 2 * m) * 0.84, 440) : clamp(vw * 0.27, 220, 420)) - frame;
    const maxH = tall ? vh * 0.3 : vh * 0.62;
    const k = Math.min(maxW / p.w, maxH / p.h) * scale;
    photo.style.width = Math.round(p.w * k) + "px";
    photo.style.height = Math.round(p.h * k) + "px";
  }

  function render() {
    const vw = innerWidth, vh = innerHeight;
    const tall = tallScreen.matches;
    const m = Math.round(clamp(vw * 0.028, 16, 40));
    document.documentElement.style.setProperty("--m", m + "px");
    svg.setAttribute("viewBox", `0 0 ${vw} ${vh}`);

    const latest = posts[posts.length - 1];
    const pts = posts.map((p) => project([p.lon, p.lat]));
    const box = bounds([project(FOCUS[0]), project(FOCUS[1]), ...pts]);
    const pad = 14;
    box[0] -= pad; box[1] -= pad; box[2] += pad; box[3] += pad;

    let cw = 0, ch = 0;
    if (latest) {
      card.hidden = false;
      caption.classList.remove("clamped");
      // Keep the card on screen: trim a long caption to the lines that fit
      // (the full text shows with the enlarged photo), then shrink the photo.
      const room = tall ? vh * 0.62 : vh - 2 * m;
      for (let scale = 1, i = 0; i < 4; i++) {
        sizePhoto(latest, tall, vw, vh, m, scale);
        ({ width: cw, height: ch } = card.getBoundingClientRect());
        if (ch <= room) break;
        if (!caption.hidden && !caption.classList.contains("clamped")) {
          const lh = parseFloat(getComputedStyle(caption).lineHeight);
          const rest = ch - caption.getBoundingClientRect().height + 16;
          caption.style.setProperty("--lines", Math.max(2, Math.floor((room - rest) / lh)));
          caption.classList.add("clamped");
        } else {
          scale *= Math.max(0.5, 1 - (ch - room) / photo.offsetHeight);
        }
      }
    }
    const head = header.getBoundingClientRect();
    let area = tall
      ? [m, head.bottom + m, vw - m, latest ? vh - m - ch - m * 1.5 : vh - m]
      : [m, m, latest ? vw - cw - m * 3 : vw - m, vh - m];
    area[2] = Math.max(area[2], area[0] + 120);
    area[3] = Math.max(area[3], area[1] + 120);
    let t = fit(box, area);
    let xy = pts.map(t.at);
    // Never hide a mark under the title.
    const covered = ([x, y]) => x > head.left - 12 && x < head.right + 12 && y > head.top - 12 && y < head.bottom + 12;
    if (!tall && xy.some(covered)) {
      area[3] = head.top - m / 2;
      t = fit(box, area);
      xy = pts.map(t.at);
    }
    land.setAttribute("transform", `translate(${f(t.tx)} ${f(t.ty)}) scale(${t.s * MAP.q})`);
    land.style.setProperty("--shelf-w", f(clamp(t.s * 2.6, 2.5, 7)));

    trail.replaceChildren();
    const routes = el("g", {}, trail);
    const marks = el("g", {}, trail);
    const k = clamp(t.s / 2, 0.72, 1);
    const ROLD = 5.5 * k, RNOW = Math.max(7.5, 9 * k);
    const gap = (i) => (i === xy.length - 1 ? RNOW : ROLD) + 5;
    // Timing for the one-time drawing animation.
    const segs = [];
    for (let i = 1; i < xy.length; i++) {
      segs.push(arc(xy[i - 1], xy[i], gap(i - 1), gap(i)));
    }
    const total = segs.reduce((s, a) => s + (a ? a.length : 0), 0);
    const T = clamp(segs.length * 220, 0, 1500);
    let clock = 150;
    const markAt = [clock];
    segs.forEach((a) => {
      const dur = a && total ? (T * a.length) / total : 0;
      if (a) {
        const mask = el("mask", { id: "m" + markAt.length, maskUnits: "userSpaceOnUse" }, routes);
        const reveal = el("path", { d: a.d, fill: "none", stroke: "#fff", "stroke-width": 8, "stroke-dasharray": f(a.length + 1) }, mask);
        el("path", { d: a.d, class: "route", mask: `url(#m${markAt.length})` }, routes);
        if (animate) {
          reveal.classList.add("draw");
          reveal.style.setProperty("--len", f(a.length + 1));
          reveal.style.setProperty("--t", Math.round(dur) + "ms");
          reveal.style.setProperty("--d", Math.round(clock) + "ms");
        }
      }
      clock += dur;
      markAt.push(clock);
    });

    xy.forEach((p, i) => {
      const now = i === xy.length - 1;
      const x = el("path", { d: xPath(p, now ? RNOW : ROLD, rng(i + 1)), class: now ? "x now" : "x" }, marks);
      if (animate) {
        x.classList.add("pop");
        x.style.setProperty("--d", Math.round(markAt[i] - 60) + "ms");
      }
    });

    if (latest) {
      const last = xy[xy.length - 1];
      let left, top;
      if (tall) {
        top = vh - m - ch;
        left = clamp(last[0] - cw / 2, m, vw - m - cw);
      } else {
        left = vw - m - cw;
        top = clamp(last[1] - (photo.offsetHeight / 2 + 7), m, vh - m - ch);
      }
      card.style.left = Math.round(left) + "px";
      card.style.top = Math.round(top) + "px";

      // The red line from the photo to the last X.
      const end = [clamp(last[0], left, left + cw), clamp(last[1], top, top + ch)];
      const dx = end[0] - last[0], dy = end[1] - last[1], len = Math.hypot(dx, dy);
      const start = [last[0] + (dx / len) * (RNOW + 5), last[1] + (dy / len) * (RNOW + 5)];
      if (len > RNOW + 12) {
        const length = len - RNOW - 5;
        const line = el("path", { d: `M${f(start[0])} ${f(start[1])}L${f(end[0])} ${f(end[1])}`, class: "link", "stroke-dasharray": f(length + 1) }, trail);
        const pin = el("circle", { cx: f(end[0]), cy: f(end[1]), r: 2.6, class: "pin" }, trail);
        if (animate) {
          const d = clock + 200;
          line.classList.add("draw");
          line.style.setProperty("--len", f(length + 1));
          line.style.setProperty("--t", "420ms");
          line.style.setProperty("--d", Math.round(d) + "ms");
          pin.classList.add("pop");
          pin.style.setProperty("--d", Math.round(d + 380) + "ms");
          card.classList.add("fade");
          card.style.setProperty("--d", Math.round(d + 300) + "ms");
        }
      }
    }
    animate = false; // only the first drawing is animated
  }

  function show(data) {
    posts = (data && Array.isArray(data.posts) ? data.posts : []).filter(
      (p) => Number.isFinite(p.lat) && Number.isFinite(p.lon),
    );
    const latest = posts[posts.length - 1];
    if (latest) {
      status.textContent = lastSeen(latest);
      photoImg.src = viewerImg.src = latest.photo;
      photoImg.alt = viewerImg.alt = latest.caption || "Noel's latest photo";
      caption.textContent = viewerCaption.textContent = latest.caption || "";
      caption.hidden = viewerCaption.hidden = !latest.caption;
      mapLabel.textContent = `Map of Southeast Asia with ${posts.length} marked ${posts.length === 1 ? "place" : "places"}, joined in the order Noel visited them. ${status.textContent}`;
    } else {
      status.textContent = "No photos yet.";
    }
    render();
  }

  photo.addEventListener("click", () => viewer.showModal());
  viewer.addEventListener("click", () => viewer.close());
  let pending = false;
  addEventListener("resize", () => {
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => { pending = false; render(); });
  });

  const fonts = Promise.race([document.fonts ? document.fonts.ready : null, new Promise((r) => setTimeout(r, 700))]);
  const data = fetch("data.json", { cache: "no-cache" })
    .then((r) => (r.ok ? r.json() : { posts: [] }))
    .catch(() => ({ posts: [] }));
  Promise.all([data, fonts]).then(([d]) => show(d));
})();
