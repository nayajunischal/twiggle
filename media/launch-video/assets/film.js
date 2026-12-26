/* One paused timeline, timed to the voice. C[id] = [start, end] of each spoken sentence. */
(function () {
  const V = +document.querySelector("#root").dataset.height > 1080; // the 9:16 cut: same timing, its own layout
  const C = window.CUES, END = 58.6;
  const tl = gsap.timeline({ paused: true });
  const $ = (s) => document.querySelector(s), $$ = (s) => [...document.querySelectorAll(s)];
  const init = (el, v) => gsap.set(el, v);
  const vis = (el, on, t) => tl.set(el, { autoAlpha: on ? 1 : 0 }, t);
  const to = (el, v, t) => tl.to(el, v, t);
  const fx = [], snd = (n, t, g = 0.5, r = 1) => fx.push([n, t, g, r]);

  /* ---------- the set ---------- */
  const line = add(`<div id="ground" style="left:-6000px;top:736px;width:24000px;height:9px;background:${INK}"></div>`);
  const branch = add(`<div id="branch" style="left:0;top:0;width:10px;height:10px"><svg width="10" height="10"><path id="br" d="M250 740 Q330 740 350 790 Q372 836 440 836 H800" ${st("none", 11)}/><g id="commit"><circle cx="560" cy="836" r="22" ${st("#ff6a4d", 9)}/><text x="600" y="814" font-size="46">fix-search</text></g></svg></div>`);
  add(`<div id="sign" style="left:${V ? -140 : 860}px;top:${V ? -1980 : -420}px;width:1180px;height:520px"><svg width="1180" height="520"><path d="M200 300 V520 M980 300 V520" ${st("none", 14)}/><rect x="8" y="8" width="1164" height="300" rx="34" ${st("#fff", 13)}/><text x="590" y="232" font-size="250" text-anchor="middle" style="font-weight:800;letter-spacing:-8px">Twiggle</text></svg></div>`);
  room("A", 0, ["fix-login", "free", "fix-search", "checking…", "free", "dark-mode"]);
  const BX = V ? 0 : 1000, BY = V ? -780 : 0, DX = V ? 0 : 2000, DY = V ? -1560 : 0; // side by side, or a tower
  room("B", BX, ["add-tests", "free"], BY);
  room("D", DX, ["update-docs", "free"], DY);
  room("Y", 9000, ["your folder"]);
  add(`<div class="chip" id="wt" style="left:${V ? 0 : 1010}px;top:800px;height:130px;font-size:72px;line-height:130px;border-radius:30px;padding:0 50px">$ git worktree add</div>`);
  add(`<div id="dnd" style="left:9368px;top:74px;width:190px;height:230px"><svg width="190" height="230"><path d="M95 4 L40 66 M95 4 L150 66" ${st("none", 7)}/><rect x="6" y="64" width="178" height="150" rx="18" ${st("#ff6a4d", 9)}/><text x="95" y="112" font-size="40" text-anchor="middle">Do not</text><text x="95" y="154" font-size="40" text-anchor="middle">disturb</text><path d="M62 184 H128" ${st("none", 7)}/></svg></div>`);
  sprig("S", -620, 306);
  add(`<div id="key" style="left:-400px;top:330px;width:200px;height:90px"><svg width="200" height="90"><circle cx="34" cy="45" r="24" ${st("#ffc83d", 9)}/><path d="M58 45 H120 M98 45 V66 M118 45 V62" ${st("none", 10)}/></svg></div>`);
  add(`<div id="env" style="left:768px;top:536px;width:110px;height:130px"><svg width="110" height="130"><path d="M8 8 H70 L100 38 V122 H8 Z" ${st("#ffc83d", 9)}/><path d="M70 8 V38 H100" ${st("none", 7)}/><text class="m" x="54" y="88" font-size="33" text-anchor="middle" style="font-weight:700">.env</text></svg></div>`);
  add(`<div class="chip" id="msg" style="left:62px;top:102px;height:78px;font-size:33px;line-height:78px">unapproved environment file: '.env'</div>`);
  add(`<div class="chip" id="lock" style="left:62px;top:102px;height:78px;font-size:33px;line-height:78px">package-lock.json: unchanged</div>`);
  const tick = (id, x, y, s = 74) => add(`<div id="${id}" style="left:${x - s / 2}px;top:${y - s / 2}px;width:${s}px;height:${s}px"><svg width="${s}" height="${s}" viewBox="0 0 74 74"><circle cx="37" cy="37" r="32" ${st("#7adbbc", 8)}/><path d="M22 38 L33 49 L53 26" ${st("none", 8)}/></svg></div>`);
  tick("k0", 768, 256, 100); tick("k1", 340, 214); tick("k2", 700, 176); tick("k3", 208, 398); tick("k4", 776, 262);
  /* twelve crates */
  const pile = [];
  for (let i = 0; i < 12; i++) { const x = 5960 + (i % 4) * 226, y = 736 - Math.floor(i / 4) * 178; pile.push(add(`<div class="pile" style="left:${x}px;top:${y - 178}px;width:226px;height:178px"><svg width="226" height="178">${crate(113, 174, "install", 218)}</svg></div>`)); }
  const num = (id, n, a, b) => add(`<div id="${id}" style="left:${V ? 5966 : 5020}px;top:${V ? -480 : 60}px;width:860px;height:640px"><svg width="860" height="640"><text x="0" y="430" font-size="560" style="font-weight:800;letter-spacing:-22px">${n}</text><text x="12" y="548" font-size="76">${a}</text><text x="12" y="624" font-size="54" style="font-weight:500">${b}</text></svg></div>`);
  num("n15", "15", "tasks", "run both ways"); num("n12", "12", "installs", "a fresh folder for each task"); num("n1", "1", "install", "with Twiggle");
  add(`<div id="note" style="left:5966px;top:${V ? 772 : 104}px;width:900px;height:70px"><svg width="900" height="70"><text x="0" y="52" font-size="46" style="font-weight:500">Scripted test on one Mac</text></svg></div>`);
  sprig("E", 12000, 0);
  agent("yel", "#ffc83d"); agent("blu", "#6f9bff"); agent("cor", "#ff6a4d");

  /* ---------- helpers ---------- */
  const w = $("#world");
  const cam = (cx, cy, s) => ({ x: (V ? 540 : 960) - cx * s, y: (V ? 1060 : 654) - cy * s, scale: s });
  const move = (t, d, cx, cy, s, ease = "power3.inOut") => to(w, { ...cam(cx, cy, s), duration: d, ease }, t);
  const ROOM = (x, y = 0) => [x + 450, y + 345, V ? 1.06 : 1.1];
  const DOOR = (x) => (V ? [x + 365, 345, 0.84] : [x + 390, 345, 1.1]); // room to stand outside
  init(w, cam(...(V ? DOOR(0) : ROOM(0))));
  if (V) move(1.9, 0.8, ...ROOM(0));
  const pop = (el, t, from = 0.3, ease = "back.out(1.9)", d = 0.34) => { vis(el, 1, t); tl.fromTo(el, { scale: from }, { scale: 1, duration: d, ease, immediateRender: false }, t); };
  const gone = (el, t) => vis(el, 0, t);
  const place = (a, x, y, t) => tl.set(a, { x, y, scaleX: 1, scaleY: 1, autoAlpha: 1 }, t);
  const hop = (a, t, x, y, d, h, n = 1, sound = 0.32) => {     // n hops from wherever it is to (x, y)
    const k = pos[a], x0 = k[0], y0 = k[1], s = d / n;
    to(a, { x, duration: d, ease: "none" }, t);
    for (let i = 0; i < n; i++) {
      const a0 = y0 + ((y - y0) * i) / n, a1 = y0 + ((y - y0) * (i + 1)) / n, top = Math.min(a0, a1) - h, q = t + i * s;
      to(a, { y: top, duration: s * 0.5, ease: "power2.out" }, q);
      to(a, { y: a1, duration: s * 0.5, ease: "power2.in" }, q + s * 0.5);
      to(a, { scaleY: 0.86, scaleX: 1.1, duration: 0.05 }, q + s); to(a, { scaleY: 1, scaleX: 1, duration: 0.12, ease: "power2.out" }, q + s + 0.05);
      if (sound) snd("step", q + s, sound, 0.9 + ((i * 7 + x0) % 5) * 0.05);
    }
    pos[a] = [x, y];
  };
  const pos = { "#cor": [V ? -150 : -250, 655], "#yel": [150, -500], "#blu": [700, -500], "#S": [0, 0] };
  const at = (a, x, y, t) => { pos[a] = [x, y]; place(a, x, y, t); };
  const look = (a, t, x, y) => to(`${a}-pup`, { x, y, duration: 0.12, ease: "power2.out" }, t);
  const blink = (a, t) => { to(`${a}-eyes`, { scaleY: 0.08, duration: 0.05 }, t); to(`${a}-eyes`, { scaleY: 1, duration: 0.08 }, t + 0.08); };
  const mood = (a, happy, t) => { vis(`${a}-smile`, happy, t); vis(`${a}-flat`, !happy, t); };
  ["#cor", "#yel", "#blu"].forEach((a) => { init(a, { x: pos[a][0], y: pos[a][1], transformOrigin: "50% 100%" }); init(`${a}-eyes`, { transformOrigin: "50% 50%" }); init(`${a}-flat`, { autoAlpha: 0 }); });
  init(["#yel", "#blu", "#key", "#env", "#msg", "#lock", "#wt", "#dnd", "#sign", "#S", "#E", "#end", "#br", "#commit", "#n15", "#n12", "#n1", "#k0", "#k1", "#k2", "#k3", "#k4", ".pile"], { autoAlpha: 0 });
  const label = (r, i, t) => { $$(`.${r}-lab`).forEach((e, j) => vis(e, j === i, t)); const e = `#${r}-lab${i}`; tl.fromTo(e, { y: 26 }, { y: 0, duration: 0.18, ease: "power3.out", immediateRender: false }, t); };
  ["A", "B", "D", "Y"].forEach((r) => {
    $$(`.${r}-lab`).forEach((e, j) => init(e, { autoAlpha: j ? 0 : 1 }));
    init([`#${r}-ghost`, `.${r}-crate`, `#${r}-bar`], { autoAlpha: 0 }); init(`.${r}-cl`, { strokeDasharray: "300 300", strokeDashoffset: 300 });
    init(`#${r}-fill`, { scaleX: 0, transformOrigin: "0% 50%" });
    if (r !== "Y") { init(`.${r}-item`, { autoAlpha: 0, transformOrigin: "50% 100%" }); init(`#${r}-lamp`, { transformOrigin: "50% 0%" }); init(`#${r}-lit`, { autoAlpha: 0 }); }
  });
  init(["#B", "#D"], { autoAlpha: 0, transformOrigin: "50% 100%" });
  const code = (r, t, gap = 0.22) => $$(`.${r}-cl`).forEach((e, i) => { tl.set(e, { strokeDashoffset: 300 }, t); to(e, { strokeDashoffset: 0, duration: 0.3, ease: "power1.inOut" }, t + i * gap); snd("key", t + i * gap + 0.05, 0.3, 0.95); snd("key", t + i * gap + 0.17, 0.24, 1.07); });
  const wipe = (r, t) => tl.set(`.${r}-cl`, { strokeDashoffset: 300 }, t);

  /* headline strip */
  const title = (txt, a, b) => {
    const e = document.createElement("div"); e.className = "title"; const ws = txt.split(" "), cut = ws.map((_, i) => Math.max(ws.slice(0, i + 1).join(" ").length, ws.slice(i + 1).join(" ").length)); // 9:16: the evenest two lines
    const brk = V && txt.length > 17 ? cut.indexOf(Math.min(...cut)) : -1;
    e.style.fontSize = V ? Math.min(114, Math.floor(915 / ((brk < 0 ? txt.length : cut[brk]) * 0.468))) + "px" : Math.min(104, Math.floor(1690 / (txt.length * 0.468))) + "px";
    e.innerHTML = ws.map((x, i) => `<span style="display:inline-block">${x}</span>${i === brk ? "<br>" : " "}`).join(""); $("#titles").appendChild(e);
    if (a > 0) { init(e, { autoAlpha: 0 }); vis(e, 1, a); tl.fromTo(e.querySelectorAll("span"), { opacity: 0, filter: "blur(7px)" }, { opacity: 1, filter: "blur(0px)", duration: 0.14, stagger: 0.05, ease: "power2.out" }, a); }
    if (b) vis(e, 0, b);
  };
  const T = [["Your agent is ready to work", 0], ["Its folder isn’t", C.hook2[0]], ["Each agent needs its own folder", C.why1[0]], ["Git can make those", C.why2[0]], ["But they start without your packages", C.why3[0]], ["So the agent has to install them", C.why4[0]], ["Then the next one does it again", C.why5[0]], ["And the next", C.why6[0]], ["Twiggle reuses folders, like hotel rooms", C.tw[0]], ["Check in, get a branch, do the work", C.in1[0]], ["Check out. The work stays on the branch", C.in2[0]], ["Then Twiggle checks the room", C.ck1[0]], ["Nothing unsaved", C.ck2[0]], ["No secret files left behind", C.ck3[0]], ["The next agent walks in", C.nx1[0]], ["If the setup fits, it’s all installed", C.nx2[0]], ["We ran the same 15 tasks", C.num[0]], ["And your own folder?", C.own1[0]], ["Never given away", C.own2[0]]];
  const STRIP = C.end1[0] - 0.7;
  T.forEach(([s, a], i) => title(s, a, i + 1 < T.length ? T[i + 1][1] : STRIP));

  /* ---------- 1. ready / not ready ---------- */
  look("#cor", 0.01, 9, 0);
  hop("#cor", 0.3, 380, 655, 1.7, 74, 3);
  look("#cor", 2.35, 8, -7); look("#cor", 2.75, -9, -3); look("#cor", 3.2, 0, 0); mood("#cor", 0, 3.2); blink("#cor", 3.75); blink("#cor", 4.35);

  /* ---------- 2. several agents, one folder each ---------- */
  const a = C.why1[0];
  at("#yel", 150, -60, a + 0.2); hop("#yel", a + 0.21, 170, 655, 0.42, 0); mood("#yel", 1, a);
  at("#blu", 700, -60, a + 0.55); hop("#blu", a + 0.56, 600, 655, 0.42, 0); look("#cor", a + 0.6, 9, 0); look("#cor", a + 0.9, -9, 0);
  move(a + 1.7, 0.8, ...(V ? [450, -510, 0.48] : [1450, 390, 0.6]));
  const split = a + 2.35;
  pop("#B", split, 0.3); pop("#D", split + 0.22, 0.3); snd("pop", split, 0.5); snd("pop", split + 0.22, 0.5, 1.12);
  hop("#blu", split + 0.4, DX + 380, DY + 655, 0.75, V ? 160 : 330); hop("#yel", split + 0.55, BX + 380, BY + 655, 0.7, V ? 160 : 260);
  look("#cor", split + 0.6, 0, 0);
  pop("#wt", C.why2[0] + 0.1, 0.6, "back.out(1.5)"); snd("key", C.why2[0] + 0.1, 0.5, 0.7); gone("#wt", C.why4[0] + 0.3);
  ["A", "B", "D"].forEach((r, i) => { const t = C.why3[0] + 0.9 + i * 0.16; vis(`#${r}-ghost`, 1, t); snd("tick", t, 0.4); });
  mood("#yel", 0, C.why3[0] + 1.1); mood("#blu", 0, C.why3[0] + 1.25);

  /* ---------- 3. install, again, and again ---------- */
  const install = (r, x, t, d, ag) => {
    vis(`#${r}-bar`, 1, t); to(`#${r}-fill`, { scaleX: 1, duration: d, ease: "none" }, t);
    ["shelf", "plant", "lamp", "desk"].forEach((k, i) => {
      const s = t + (d * (i + 0.15)) / 4.3, fall = Math.min(0.26, d / 6), hold = Math.min(0.34, d / 7), c = `#${r}-c-${k}`;
      vis(c, 1, s); tl.fromTo(c, { y: -560 }, { y: 0, duration: fall, ease: "power2.in", immediateRender: false }, s); snd("thud", s + fall, d > 2 ? 0.42 : 0.3, 1 + i * 0.05);
      gone(c, s + fall + hold); pop(`#${r}-${k}`, s + fall + hold, 0.5, "back.out(2)", 0.26);
    });
    gone(`#${r}-ghost`, t + d * 0.93); vis(`#${r}-lit`, 1, t + d * 0.97); gone(`#${r}-bar`, t + d + 0.12);
    look(ag, t + 0.1, 6, -8);
  };
  const i1 = C.why4[0] + 0.55, d1 = C.why4[1] - i1 + 0.05;
  move(C.why4[0] - 0.25, 0.65, ...ROOM(0));
  install("A", 0, i1, d1, "#cor"); blink("#cor", i1 + 0.9); look("#cor", i1 + 1.7, -8, 4); blink("#cor", i1 + 2.4); look("#cor", i1 + 2.8, 6, -6);
  move(C.why5[0] - 0.3, 0.45, ...ROOM(BX, BY)); install("B", 1000, C.why5[0] + 0.12, 1.4, "#yel");
  move(C.why6[0] - 0.25, 0.4, ...ROOM(DX, DY)); install("D", 2000, C.why6[0] + 0.1, 0.85, "#blu");

  /* ---------- 4. the hotel ---------- */
  const hit = C.tw[0] - 0.06, open = C.tw[0] + 1.35;
  const WIDE = V ? [140, -924, 0.46] : [1130, 235, 0.52], drop = cam(...WIDE), at0 = `${drop.x - 400 * drop.scale}px ${drop.y + 500 * drop.scale}px`;
  move(hit - 0.72, 0.72, ...WIDE);
  snd("whoosh", hit - 0.25, 0.32);
  vis("#S", 1, hit - 0.42);
  init("#S", { transformOrigin: "50% 100%" }); init(["#S-head", "#E-head"], { y: 245, x: 34, rotation: 7, transformOrigin: "50% 100%" }); init(["#S-paw", "#E-paw"], { autoAlpha: 0 });
  tl.fromTo("#S", { y: -1300, rotation: -9 }, { y: 0, rotation: 0, duration: 0.42, ease: "power2.in", immediateRender: false }, hit - 0.42);
  tl.fromTo("#S", { scaleX: 1.16, scaleY: 0.8 }, { scaleX: 1, scaleY: 1, duration: 0.5, ease: "elastic.out(1,0.5)", immediateRender: false }, hit);
  snd("impact", hit, 0.8);
  init("#mint", { clipPath: `circle(0px at ${at0})` }); to("#mint", { clipPath: `circle(2300px at ${at0})`, duration: 0.6, ease: "power2.inOut" }, hit);
  ["#cor", "#yel", "#blu"].forEach((g, i) => { to(g, { scaleX: 0, scaleY: 0, duration: 0.14, ease: "power2.in" }, hit + 0.12 + i * 0.12); gone(g, hit + 0.3 + i * 0.12); });
  const rise = (s, t) => { to(`#${s}-head`, { y: 0, x: 0, rotation: 0, duration: 0.5, ease: "power4.out" }, t); vis(`#${s}-paw`, 1, t + 0.28); tl.fromTo(`#${s}-paw`, { y: -22 }, { y: 0, duration: 0.14, ease: "power2.in", immediateRender: false }, t + 0.28); snd("pop", t + 0.05, 0.5, 1.15); };
  rise("S", hit + 0.45);
  const eyes = (s, t, x, y) => to(`.${s}-p`, { x, y, duration: 0.12, ease: "power2.out" }, t);
  vis("#sign", 1, open); tl.fromTo("#sign", { y: 420 }, { y: 0, duration: 0.5, ease: "back.out(1.3)", immediateRender: false }, open); snd("whoosh", open + 0.1, 0.22, 1.2);
  ["A", "B", "D"].forEach((r, i) => { label(r, 1, open + 0.25 + i * 0.12); snd("tick", open + 0.25 + i * 0.12, 0.45, 1 + i * 0.08); });

  /* ---------- 5. check in, check out ---------- */
  const DESK = V ? [35, -115, 0.585] : [130, 425, 0.87];
  const b = C.in1[0];
  move(b - 0.5, 0.7, ...DESK);
  at("#cor", -1120, 740, b - 0.3); mood("#cor", 1, b - 0.3); look("#cor", b - 0.3, 9, 0);
  hop("#cor", b - 0.15, -770, 740, 0.7, 60, 2); eyes("S", b, -14, 3);
  vis("#key", 1, b + 0.62); tl.fromTo("#key", { x: 0, y: 60, scale: 0.4 }, { x: -260, y: 170, scale: 1, duration: 0.4, ease: "power3.out", immediateRender: false }, b + 0.62); snd("ding", b + 0.66, 0.4);
  gone("#key", b + 1.12); eyes("S", b + 1.2, 4, 0);
  hop("#cor", b + 1.12, 370, 655, 0.8, 470); snd("whoosh", b + 1.45, 0.16, 1.3);
  label("A", 2, b + 1.75); snd("tick", b + 1.75, 0.5);
  code("A", b + 2.15, 0.2);
  const o = C.in2[0];
  look("#cor", o - 0.05, -9, 0); vis("#env", 1, o + 0.05); tl.fromTo("#env", { y: -170, rotation: -40 }, { y: 0, rotation: 8, duration: 0.38, ease: "bounce.out", immediateRender: false }, o + 0.05);
  eyes("S", o + 0.4, -14, 2);
  hop("#cor", o + 0.12, -790, 740, 0.85, 470); hop("#cor", o + 1.0, -1300, 740, 0.7, 60, 2);
  init("#br", { strokeDasharray: "760 760", strokeDashoffset: 760 });
  vis("#br", 1, o + 0.95); to("#br", { strokeDashoffset: 0, duration: 0.5, ease: "power2.inOut" }, o + 0.95);
  init("#commit", { transformOrigin: "10% 80%" }); pop("#commit", o + 1.4, 0.2, "back.out(2.2)"); snd("pop", o + 1.4, 0.55, 0.9);

  /* ---------- 6. Sprig checks the room ---------- */
  const c = C.ck1[0];
  move(c - 0.45, 0.65, ...ROOM(0));
  hop("#S", c - 0.42, 860, -86, 0.6, 420, 1, 0); snd("thud", c + 0.18, 0.6, 0.8);
  label("A", 3, c + 0.3); wipe("A", C.ck2[0] + 0.95);
  eyes("S", c + 0.35, -15, 3); eyes("S", c + 0.8, 7, -5); eyes("S", c + 1.25, -10, 0);
  eyes("S", C.ck2[0], 7, -3); pop("#k0", C.ck2[0] + 0.45); snd("ding", C.ck2[0] + 0.45, 0.4, 1.1); gone("#k0", C.ck3[0] + 0.1);
  const e = C.ck3[0];
  eyes("S", e, 7, 9); vis("#msg", 1, e + 0.02); tl.fromTo("#msg", { clipPath: "inset(0 100% 0 0 round 20px)" }, { clipPath: "inset(0 0% 0 0 round 20px)", duration: 0.28, ease: "power3.out", immediateRender: false }, e + 0.02);
  to("#env", { rotation: -8, duration: 0.08, repeat: 5, yoyo: true }, e + 0.1); snd("key", e + 0.05, 0.6, 0.65);
  to("#env", { x: -325, duration: 0.5, ease: "power1.inOut" }, e + 1.35); to("#env", { y: -390, duration: 0.27, ease: "power2.out" }, e + 1.35); to("#env", { y: -205, scale: 0.3, duration: 0.23, ease: "power2.in" }, e + 1.62);
  gone("#env", e + 1.85); snd("whoosh", e + 1.5, 0.2, 1.3); snd("pop", e + 1.85, 0.5, 0.85); eyes("S", e + 1.4, -2, -6);

  /* ---------- 7. the next agent ---------- */
  const n = C.nx1[0];
  gone("#msg", n - 0.3);
  move(n - 0.35, 0.65, ...DESK); label("A", 4, n - 0.3);
  hop("#S", n - 0.4, 0, 0, 0.55, 420, 1, 0); snd("thud", n + 0.15, 0.5, 0.85); eyes("S", n + 0.25, -14, 3);
  at("#yel", -1120, 740, n - 0.1); mood("#yel", 1, n - 0.1); look("#yel", n - 0.1, 9, 0);
  hop("#yel", n, -780, 740, 0.62, 60, 2); hop("#yel", n + 0.72, 370, 655, 0.8, 470); eyes("S", n + 1.1, 6, 0); snd("whoosh", n + 1.0, 0.16, 1.3);
  label("A", 5, n + 1.5); snd("tick", n + 1.5, 0.5);
  const f = C.nx2[0];
  move(f - 0.25, 0.7, ...ROOM(0));
  vis("#lock", 1, f + 0.25); tl.fromTo("#lock", { clipPath: "inset(0 100% 0 0 round 20px)" }, { clipPath: "inset(0 0% 0 0 round 20px)", duration: 0.28, ease: "power3.out", immediateRender: false }, f + 0.25); snd("key", f + 0.28, 0.5, 0.7);
  look("#yel", f + 0.2, 6, -8);
  ["#k1", "#k3", "#k2", "#k4"].forEach((k, i) => { pop(k, f + 1.35 + i * 0.17); snd("pop", f + 1.35 + i * 0.17, 0.4, 0.95 + i * 0.09); });
  look("#yel", f + 2.0, 9, 2); code("A", f + 2.15, 0.2);

  /* ---------- 8. twelve became one ---------- */
  const g = C.num[0];
  move(g - 0.5, 0.75, ...(V ? [6418, 82, 0.92] : [5930, 372, 1])); snd("whoosh", g - 0.12, 0.3, 0.9);
  vis("#n15", 1, g - 0.5); gone("#n15", g + 1.3); vis("#n12", 1, g + 1.3); snd("tick", g + 1.3, 0.5, 0.8);
  pile.forEach((p, i) => { const t = g + 1.05 + i * 0.055; vis(p, 1, t); tl.fromTo(p, { y: -760 }, { y: 0, duration: 0.24, ease: "power2.in", immediateRender: false }, t); snd("thud", t + 0.24, 0.26, 0.95 + (i % 4) * 0.06); });
  const one = g + 2.72;
  gone("#n12", one); vis("#n1", 1, one); tl.fromTo("#n1", { scale: 1.12, transformOrigin: "0% 60%" }, { scale: 1, duration: 0.4, ease: "power4.out", immediateRender: false }, one); snd("impact", one, 0.5, 1.25);
  pile.forEach((p, i) => { if (i === 1) return; const dx = [-300, 0, 400, 800][i % 4], t = one - 0.12 + (i % 3) * 0.02; to(p, { x: dx, y: -1000 - (i % 5) * 60, rotation: (i % 2 ? 1 : -1) * 50, duration: 0.42, ease: "power2.in" }, t); gone(p, t + 0.43); });
  to(pile[1], { x: 110, scale: 1.7, transformOrigin: "50% 100%", duration: 0.45, ease: "back.out(1.5)" }, one + 0.1);

  /* ---------- 9. your own folder ---------- */
  const y = C.own1[0];
  move(y - 0.5, 0.7, ...DOOR(9000)); snd("whoosh", y - 0.15, 0.28);
  code("Y", y + 0.1, 0.45);
  init("#dnd", { transformOrigin: "50% 2%" }); vis("#dnd", 1, y + 0.75);
  tl.fromTo("#dnd", { rotation: 26, scale: 0.6 }, { rotation: 0, scale: 1, duration: 1.3, ease: "elastic.out(1.1,0.28)", immediateRender: false }, y + 0.75); snd("pop", y + 0.78, 0.5, 0.8);
  at("#blu", 8440, 694, y - 0.1); mood("#blu", 1, y - 0.1); look("#blu", y - 0.1, 9, 0);
  hop("#blu", y + 0.05, 8840, 694, 0.9, 56, 2); look("#blu", y + 1.05, 9, -8); mood("#blu", 0, y + 1.3); blink("#blu", y + 1.45);
  look("#blu", C.own2[0] + 0.35, -9, 0); hop("#blu", C.own2[0] + 0.45, 8380, 694, 0.9, 56, 2);

  /* ---------- 10. ready ---------- */
  const z = C.end1[0];
  to("#strip", { y: V ? -500 : -240, duration: 0.4, ease: "power3.inOut" }, z - 0.75);
  to(w, { x: (V ? 440 : 390) - 12220 * 1.3, y: (V ? 640 : 520) - 220 * 1.3, scale: 1.3, duration: 0.75, ease: "power3.inOut" }, z - 0.8); snd("whoosh", z - 0.45, 0.3, 0.95);
  to("#ground", { autoAlpha: 0, duration: 0.2 }, z - 0.75);
  vis("#E", 1, z - 0.8); rise("E", z - 0.1); eyes("E", z + 0.1, 8, 3);
  vis("#end", 1, z);
  const nm = $("#name"); nm.innerHTML = [...nm.textContent].map((q) => `<span style="display:inline-block">${q}</span>`).join("");
  tl.fromTo("#name span", { opacity: 0, filter: "blur(10px)" }, { opacity: 1, filter: "blur(0px)", duration: 0.14, stagger: 0.04 }, z);
  const soft = (el, t) => tl.fromTo(el, { opacity: 0, filter: "blur(8px)" }, { opacity: 1, filter: "blur(0px)", duration: 0.2 }, t);
  at("#cor", 12440, -500, C.end2[0] - 0.05); hop("#cor", C.end2[0], 12440, 500, 0.36, 0, 1, 0.6); look("#cor", C.end2[0], 0, 0); soft("#tag1", C.end2[0]); eyes("E", C.end2[0] + 0.3, 7, 9);
  soft("#tag2", C.end3[0]); hop("#cor", C.end3[0] + 0.75, 12440, 500, 0.4, 46); blink("#cor", C.end3[0] + 0.3);
  tl.fromTo("#cmd", { clipPath: "inset(0 100% 0 0 round 20px)" }, { clipPath: "inset(0 0% 0 0 round 20px)", duration: 0.4, ease: "power3.out" }, C.end3[1] + 0.15); snd("key", C.end3[1] + 0.2, 0.5, 0.75);
  blink("#cor", END - 1.4);
  tl.set({}, {}, END);

  window.__sfx = fx;
  window.__timelines = window.__timelines || {};
  window.__timelines["main"] = tl;
  tl.seek(0);
})();
