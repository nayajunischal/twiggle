/* One paused timeline. Everything on screen is a function of its time. */
(function () {
  const tl = gsap.timeline({ paused: true });
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => [...document.querySelectorAll(s)];
  const init = (el, v) => gsap.set(el, v); // true at time 0, before the timeline moves
  const vis = (el, on, t) => tl.set(el, { autoAlpha: on ? 1 : 0 }, t);

  /* ---- typing: the same person, all film long ---- */
  const LINES = [
    "// Every tenth coffee is free",
    "export function isFree(order, history) {",
    "  const past = history.filter((o) => o.name === order.name);",
    "  return past.length % 10 === 9;",
    "}",
  ];
  const CW = 34 * 0.6, LH = 52, FIRST = 4;
  const chars = [];
  $$(".mine").forEach((row, r) => {
    [...LINES[r]].forEach((c, i) => {
      const s = document.createElement("span");
      s.textContent = c;
      row.appendChild(s);
      chars.push({ s, r, i });
    });
  });
  const caret = $("#caret");
  const place = (k, t) => { // caret after character k
    const c = chars[k];
    tl.set(caret, { x: (c.i + 1) * CW, y: (FIRST + c.r) * LH }, t);
  };
  let seed = 7;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const keys = [];
  const type = (from, to, t0, t1) => {
    const w = [];
    for (let k = from; k < to; k++) {
      const c = chars[k].s.textContent;
      w.push((c === " " ? 0.45 : 1) * (0.55 + rnd() * 0.9) + (chars[k].i === 0 ? 2.2 : 0));
    }
    const sum = w.reduce((a, b) => a + b, 0);
    let t = t0;
    for (let k = from; k < to; k++) {
      t += (w[k - from] / sum) * (t1 - t0);
      const at = Math.round(t * 30) / 30;
      tl.set(chars[k].s, { opacity: 1 }, at);
      place(k, at);
      if (chars[k].s.textContent !== " ") keys.push(at);
    }
  };
  const n1 = LINES[0].length + 11;                       // already on screen at frame 0
  const n2 = LINES[0].length + LINES[1].length + 15;     // where the bug interrupts
  chars.forEach((c, k) => init(c.s, { opacity: k < n1 ? 1 : 0 }));
  init(caret, { x: 11 * CW, y: (FIRST + 1) * LH });
  type(n1, n2, 0.15, 3.0);
  const blink = (a, b) => { for (let t = a, on = 0; t < b; t += 0.45, on = 1 - on) tl.set(caret, { opacity: on }, t); tl.set(caret, { opacity: 1 }, b); };

  /* ---- camera ---- */
  const world = $("#world");
  const cam = (cx, cy, s) => ({ x: 960 - cx * s, y: 654 - cy * s, scale: s });
  init(world, cam(680, 318, 1.1));
  const move = (t, d, c, ease) => tl.to(world, { ...cam(...c), duration: d, ease: ease || "power3.inOut" }, t);

  /* ---- titles: words sharpen in place, then hold still ---- */
  const title = (id, a, b) => {
    const el = $(id);
    el.innerHTML = el.textContent.split(" ").map((w) => `<span style="display:inline-block">${w}</span>`).join(" ");
    const words = el.querySelectorAll("span");
    if (a > 0) {
      init(el, { autoAlpha: 0 });
      tl.set(el, { autoAlpha: 1 }, a);
      tl.fromTo(words, { opacity: 0, filter: "blur(7px)" }, { opacity: 1, filter: "blur(0px)", duration: 0.16, stagger: 0.06, ease: "power2.out" }, a);
    }
    tl.set(el, { autoAlpha: 0 }, b);
  };
  title("#t1", 0, 3.1);
  title("#t2", 3.15, 5.4);
  title("#t3", 5.45, 7.6);
  title("#t4", 7.75, 9.85);
  title("#t5", 10.35, 13.35);
  title("#t6", 13.4, 16.1);
  title("#t7", 16.15, 18.4);
  title("#t8", 18.45, 21.05);
  title("#t9", 21.1, 24.55);

  /* ---- start states ---- */
  init("#mint", { clipPath: "circle(0px at 1625px 740px)" });
  ["#sprig", "#bug", "#fix", "#test", "#docs", "#end", "#paw", "#stashout"].forEach((s) => init(s, { autoAlpha: 0 }));
  init("#term", { y: 170 });

  /* ---- the bug ---- */
  tl.set("#bug", { autoAlpha: 1 }, 3.0);
  tl.fromTo("#bug", { scale: 0.3, rotation: -8, transformOrigin: "0% 100%" }, { scale: 1, rotation: 2.5, duration: 0.42, ease: "back.out(1.7)" }, 3.0);
  blink(3.2, 6.9);

  /* ---- the agent works in the same folder ---- */
  tl.to("#bug", { y: 330, x: -260, scale: 0.12, rotation: 0, duration: 0.38, ease: "power3.in" }, 5.4);
  vis("#bug", 0, 5.78);
  tl.to("#term", { y: 0, duration: 0.42, ease: "power4.out" }, 5.55);
  const cmd = $("#cmdline");
  [..."git stash"].forEach((c, i) => {
    const s = document.createElement("span"); s.textContent = c; cmd.appendChild(s);
    init(s, { opacity: 0 }); tl.set(s, { opacity: 1 }, 6.05 + i * 0.075);
  });
  vis("#stashout", 1, 7.0);
  const shown = chars.slice(0, n2);
  for (let r = 2; r >= 0; r--) tl.set(shown.filter((c) => c.r === r).map((c) => c.s), { opacity: 0 }, 7.0 + (2 - r) * 0.067);
  tl.set(caret, { x: 0, y: FIRST * LH }, 7.15);
  blink(7.3, 9.9);

  /* ---- Sprig lands, the work comes back ---- */
  const HB = 9.95; // the hit
  move(9.35, 0.62, [955, 320, 0.95]);
  tl.set("#sprig", { autoAlpha: 1 }, 9.5);
  tl.fromTo("#sprig", { y: -1100, rotation: -9, transformOrigin: "50% 100%" }, { y: 0, rotation: 0, duration: HB - 9.5, ease: "power2.in" }, 9.5);
  tl.fromTo("#sprig", { scaleX: 1.14, scaleY: 0.82 }, { scaleX: 1, scaleY: 1, duration: 0.55, ease: "elastic.out(1,0.5)", immediateRender: false }, HB);
  tl.fromTo("#mint", { clipPath: "circle(0px at 1625px 740px)" }, { clipPath: "circle(1950px at 1625px 740px)", duration: 0.6, ease: "power2.inOut", immediateRender: false }, HB);
  tl.to("#term", { y: 170, duration: 0.25, ease: "power3.in" }, HB);
  for (let r = 0; r < 3; r++) tl.set(shown.filter((c) => c.r === r).map((c) => c.s), { opacity: 1 }, HB + 0.2 + r * 0.067);
  place(n2 - 1, HB + 0.34);

  const pop = (t) => {
    tl.fromTo("#headin", { y: 245, x: 34, rotation: 7, transformOrigin: "50% 100%" }, { y: 0, x: 0, rotation: 0, duration: 0.5, ease: "power4.out", immediateRender: t < 11 }, t);
    vis("#paw", 1, t + 0.3);
    tl.fromTo("#paw", { y: -22 }, { y: 0, duration: 0.14, ease: "power2.in", immediateRender: false }, t + 0.3);
  };
  const duck = (t) => { vis("#paw", 0, t); tl.to("#headin", { y: 245, duration: 0.2, ease: "power2.in" }, t); };
  const look = (t, x, y) => tl.to(".pupil", { x, y, duration: 0.12, ease: "power2.out" }, t);
  init(".pupil", { x: 0, y: 0 });
  pop(10.45);
  look(11.3, -14, 3); look(12.6, 6, -4);

  /* you, typing again; it carries on under every shot that follows */
  type(n2, chars.length - 1, 10.95, 22.75);
  type(chars.length - 1, chars.length, 23.0, 23.3);
  blink(23.7, 24.5);

  /* ---- a folder per task, out of the box ---- */
  const out = (id, t, dx, dy) => {
    vis(id, 1, t);
    tl.fromTo(id, { x: dx, y: dy, scale: 0.12, rotation: -6, transformOrigin: "50% 50%" }, { x: 0, y: 0, scale: 1, rotation: 0, duration: 0.55, ease: "power4.out" }, t);
    tl.to("#sprig", { scaleY: 0.93, scaleX: 1.04, duration: 0.07, ease: "power2.out" }, t).to("#sprig", { scaleY: 1, scaleX: 1, duration: 0.35, ease: "back.out(3)" }, t + 0.07);
  };
  const line = (sel, t) => tl.fromTo(sel, { clipPath: "inset(0 100% 0 0)" }, { clipPath: "inset(0 0% 0 0)", duration: 0.34, ease: "power2.out" }, t);

  move(13.2, 0.6, [1945, 10, 1.2]);
  out("#fix", 13.35, -285, 380);
  look(13.4, 2, -5);
  line("#f1", 14.05); line("#f2", 14.45);
  const pass = (id, t) => {
    init(id, { autoAlpha: 0 }); vis(id, 1, t);
    tl.fromTo(id + " path", { strokeDasharray: 60, strokeDashoffset: 60 }, { strokeDashoffset: 0, duration: 0.25, ease: "power2.out" }, t);
  };
  pass("#ffoot", 15.05);

  move(15.95, 0.6, [2185, 325, 1.12]);
  out("#test", 16.1, -750, -40);
  look(16.1, 6, 4);
  $$(".t").forEach((el, i) => line(el, 16.65 + i * 0.22));
  pass("#tfoot", 17.65);

  move(18.25, 0.6, [2015, 660, 1.2]);
  out("#docs", 18.4, -355, -420);
  look(18.4, 2, 9);
  line("#d1", 19.0); line("#d2", 19.35);
  pass("#dfoot", 19.9);

  /* ---- all of it at once, then back to you ---- */
  move(20.65, 0.85, [1470, 316, 0.605]);
  look(20.9, -15, 3);
  move(22.0, 0.75, [680, 318, 1.1]);

  /* ---- everything goes back in the box ---- */
  const IN = 24.5;
  tl.to("#strip", { y: -240, duration: 0.4, ease: "power3.inOut" }, IN + 0.25);
  move(IN, 0.7, [1660, 320, 1]);
  tl.to("#you", { x: 980, y: -40, scale: 0.08, rotation: 6, duration: 0.5, ease: "power3.in" }, IN + 0.02);
  tl.to("#fix", { x: -285, y: 380, scale: 0.08, duration: 0.45, ease: "power3.in" }, IN + 0.08);
  tl.to("#test", { x: -750, y: -40, scale: 0.08, duration: 0.45, ease: "power3.in" }, IN + 0.14);
  tl.to("#docs", { x: -355, y: -420, scale: 0.08, duration: 0.45, ease: "power3.in" }, IN + 0.2);
  vis("#you", 0, IN + 0.52); vis("#fix", 0, IN + 0.53); vis("#test", 0, IN + 0.59); vis("#docs", 0, IN + 0.65);
  duck(IN + 0.15);
  // end framing: box centre on screen at (440, 560), 1.42x
  tl.to(world, { x: 440 - 1660 * 1.42, y: 560 - 320 * 1.42, scale: 1.42, duration: 0.6, ease: "power3.inOut" }, IN + 0.7);
  pop(IN + 1.25);
  look(IN + 1.3, 8, 3);

  vis("#end", 1, IN + 1.35);
  const nm = $("#name");
  nm.innerHTML = [...nm.textContent].map((c) => `<span style="display:inline-block">${c}</span>`).join("");
  tl.fromTo("#name span", { opacity: 0, filter: "blur(10px)" }, { opacity: 1, filter: "blur(0px)", duration: 0.16, stagger: 0.045, ease: "power2.out" }, IN + 1.35);
  tl.fromTo("#line", { opacity: 0, filter: "blur(8px)" }, { opacity: 1, filter: "blur(0px)", duration: 0.2 }, IN + 1.85);
  tl.fromTo("#cmd", { clipPath: "inset(0 100% 0 0 round 22px)" }, { clipPath: "inset(0 0% 0 0 round 22px)", duration: 0.45, ease: "power3.out" }, IN + 2.15);
  tl.fromTo("#where", { opacity: 0 }, { opacity: 1, duration: 0.2 }, IN + 2.45);
  look(IN + 2.2, 7, 9);
  tl.set({}, {}, 29.5);

  window.__keys = keys;
  window.__timelines = window.__timelines || {};
  window.__timelines["main"] = tl;
  tl.seek(0);
})();
