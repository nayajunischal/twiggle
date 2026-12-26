/* The cast and the set, drawn with the same marker line as Sprig. */
const INK = "#111416", W = 9;
const st = (f = "none", w = W) => `fill="${f}" stroke="${INK}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"`;
const world = document.querySelector("#world");
const add = (html) => { const d = document.createElement("div"); d.innerHTML = html.trim(); const e = d.firstElementChild; world.appendChild(e); return e; };

/* A room is a folder: the tab is the branch name, the furniture is the installed packages. */
const FOLDER = "M0 98 V34 Q0 8 26 8 H372 Q392 8 402 26 L424 66 Q430 76 444 76 H874 Q900 76 900 102 V668 Q900 694 874 694 H26 Q0 694 0 668 Z";
const ITEMS = {
  shelf: `<path d="M84 306 H352" ${st()}/><path d="M112 306 V336 M324 306 V336" ${st()}/>
    <rect x="104" y="222" width="34" height="80" ${st("#ff6a4d", 7)}/><rect x="138" y="206" width="30" height="96" ${st("#fff", 7)}/><rect x="168" y="230" width="38" height="72" ${st("#ffc83d", 7)}/>
    <path d="M226 300 L252 222 L284 233 L262 302 Z" ${st("#6f9bff", 7)}/>`,
  lamp: `<path d="M640 80 V170" ${st()}/><path d="M596 226 Q600 170 640 170 Q680 170 684 226 Z" ${st("#ffc83d")}/>`,
  plant: `<path d="M128 520 Q92 470 104 424 Q140 452 132 520 M136 520 Q132 440 172 396 Q190 456 144 520 M144 522 Q170 470 212 470 Q206 518 150 526" ${st("#7adbbc", 8)}/><path d="M94 524 H186 L174 616 H106 Z" ${st("#fff")}/>`,
  desk: `<path d="M504 470 V620 M806 470 V620" ${st()}/><rect x="474" y="446" width="362" height="28" rx="8" ${st("#fff")}/>
    <path d="M660 446 V414 M620 444 H700" ${st()}/><rect x="552" y="256" width="216" height="158" rx="16" ${st("#fff")}/>`,
};
const GHOST = `<g fill="none" stroke="#8d9694" stroke-width="6" stroke-dasharray="4 17" stroke-linecap="round">
  <path d="M84 306 H352 V210 H84 Z"/><path d="M640 80 V170 M596 226 Q600 170 640 170 Q680 170 684 226 Z"/><path d="M94 524 H186 L174 616 H106 Z M140 520 V410"/><path d="M504 474 V620 M806 474 V620 M474 446 H836 M552 256 H768 V414 H552 Z"/></g>`;
const CRATE = { shelf: [218, 306, "zod"], lamp: [640, 250, "dm-sans"], plant: [140, 616, "vite"], desk: [655, 620, "express"] };
const crate = (x, y, t, s = 170) => `<rect x="${x - s / 2}" y="${y - s * 0.78}" width="${s}" height="${s * 0.78}" rx="8" ${st("#e9c08a", 8)}/><path d="M${x - s * 0.1} ${y - s * 0.78} v${s * 0.2} h${s * 0.2} v${-s * 0.2}" ${st("#fff", 6)}/><text x="${x}" y="${y - s * 0.17}" font-size="${s * 0.2}" text-anchor="middle">${t}</text>`;

function room(id, x, labels, y = 0) {
  return add(`<div id="${id}" style="left:${x}px;top:${y}px;width:900px;height:694px" data-layout-allow-overflow><svg width="900" height="694" viewBox="0 0 900 694">
    <defs><clipPath id="${id}-cp"><path d="${FOLDER}"/></clipPath></defs>
    <path d="${FOLDER}" fill="#f4f6f5"/>
    <g clip-path="url(#${id}-cp)"><rect id="${id}-lit" x="0" y="0" width="900" height="694" fill="#fff"/><rect x="0" y="600" width="900" height="100" fill="#d9dfdd"/><path d="M0 600 H900" ${st("none", 7)}/>
      <g id="${id}-ghost">${GHOST}</g>
      ${Object.keys(ITEMS).map((k) => `<g id="${id}-${k}" class="${id}-item">${ITEMS[k]}</g>`).join("")}
      <g id="${id}-code" fill="none" stroke-width="10" stroke-linecap="round"><path class="${id}-cl" d="M580 288 H650" stroke="#ff6a4d"/><path class="${id}-cl" d="M600 316 H730" stroke="${INK}"/><path class="${id}-cl" d="M600 344 H692" stroke="${INK}"/><path class="${id}-cl" d="M580 372 H634" stroke="#2fae86"/></g>
      ${Object.keys(CRATE).map((k) => `<g id="${id}-c-${k}" class="${id}-crate">${crate(...CRATE[k])}</g>`).join("")}
    </g>
    <path d="${FOLDER}" ${st("none", 11)}/>
    ${labels.map((l, i) => `<text class="${id}-lab" id="${id}-lab${i}" x="34" y="62" font-size="46">${l}</text>`).join("")}
    <g id="${id}-bar"><rect x="492" y="622" width="384" height="58" rx="16" fill="${INK}"/><rect id="${id}-fill" x="500" y="630" width="368" height="42" rx="10" fill="#ff6a4d"/><text class="m" x="684" y="662" font-size="32" text-anchor="middle" style="fill:#fff">npm install</text></g>
  </svg></div>`);
}

/* An agent. Anchor point is its feet. */
function agent(id, color) {
  return add(`<div id="${id}" style="left:-110px;top:-250px;width:220px;height:250px" data-layout-allow-overflow><svg width="220" height="250" viewBox="0 0 220 250">
    <g id="${id}-case"><path d="M182 172 V156 Q182 150 188 150 H208 Q214 150 214 156 V172" ${st("none", 7)}/><rect x="164" y="172" width="68" height="54" rx="9" ${st("#fff", 8)}/><path d="M180 172 V226 M216 172 V226" ${st("none", 5)}/></g>
    <path d="M82 196 V240 H68 M136 196 V240 H150" ${st("none", 10)}/>
    <path id="${id}-arm" d="M176 138 Q200 142 198 156" ${st("none", 10)}/><path d="M38 138 Q18 150 24 172" ${st("none", 10)}/>
    <rect x="34" y="44" width="146" height="156" rx="46" ${st(color, 10)}/>
    <path d="M107 44 V22" ${st("none", 8)}/><circle cx="107" cy="16" r="9" ${st("#fff", 7)}/>
    <g id="${id}-eyes"><circle cx="78" cy="108" r="23" ${st("#fff", 7)}/><circle cx="134" cy="108" r="23" ${st("#fff", 7)}/><g id="${id}-pup"><circle cx="78" cy="108" r="9" fill="${INK}"/><circle cx="134" cy="108" r="9" fill="${INK}"/></g></g>
    <path id="${id}-smile" d="M92 152 Q106 166 121 152" ${st("none", 7)}/><path id="${id}-flat" d="M92 158 H121" ${st("none", 7)}/>
  </svg></div>`);
}
const sprig = (id, x, y, s = 1) => add(`<div id="${id}" class="sprig" style="left:${x}px;top:${y}px" data-layout-allow-overflow><img src="assets/box-back.png" alt=""/><div class="clip-head" data-layout-allow-overflow><div class="head" id="${id}-head"><img src="assets/head.png" alt="Sprig the sloth"/><i class="pupil a ${id}-p"></i><i class="pupil b ${id}-p"></i></div></div><img src="assets/box-front.png" alt=""/><img src="assets/paw.png" alt="" id="${id}-paw"/></div>`);
