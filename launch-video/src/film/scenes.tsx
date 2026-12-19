import React from "react";
import { Chat } from "./chat";
import { Agent, Card, Dashboard, Editor, Heading, Kiosk, kioskLines, Retype, Row } from "./pieces";
import type { Beat } from "./timeline";
import { appear, Caret, Cursor, ease, Face, k, lerp, mono, sans, typed, typeEnd, Win } from "./ui";

export type SceneProps = { t: number; b: Beat };

/* 1 · Sam, one tiny layout change away. */
export const KioskScene: React.FC<SceneProps> = ({ t }) => {
  const at = 1.5;
  const gap = t < at + 0.6 ? 8 : 16;
  const g = lerp(8, 16, ease(t, at + 0.6, 0.6));
  return (
    <>
      <Editor box={{ x: 70, y: 90, w: 1000, h: 900 }} lines={kioskLines(<Retype t={t} at={at} from="8px" to={`${gap}px`} />, "12px", 20)} />
      <Kiosk box={{ x: 900, y: 170, w: 960, h: 760 }} gap={g} pad={12} />
      <Cursor t={t} path={[{ t: 0, x: 520, y: 760 }, { t: 1.2, x: 420, y: 476 }, { t: 2.6, x: 440, y: 500 }, { t: 3.6, x: 1180, y: 650 }]} clicks={[1.35]} />
    </>
  );
};

/* 2 · Three requests land in #engineering. */
export const RequestsScene: React.FC<SceneProps> = ({ t, b }) => (
  <Chat
    box={{ x: 40, y: 30, w: 1840, h: 1020 }}
    t={t}
    channel="engineering"
    msgs={[
      { who: "ivy", time: "8:45 AM", at: b.s[0] - 0.2, react: "👀 1", text: <><span style={{ background: "#FDF1C9", color: "#1264A3", padding: "0 4px", borderRadius: 4 }}>@Sam</span> Checkout crashes on an empty cart. Can we ship a fix now?</> },
      { who: "noah", time: "8:46 AM", at: b.s[1] - 0.2, text: "Need store hours in tomorrow's Android beta. Separate PR for QA?" },
      { who: "liv", time: "8:46 AM", at: b.s[2] - 0.2, text: "Can I get a preview of the fall menu? Please hold it for Legal." },
    ]}
  />
);

/* 3 · Three installs crawl. */
export const InstallsScene: React.FC<SceneProps> = ({ t, b }) => {
  const terms = [
    ["finch / register", 0.16],
    ["finch / mobile", 0.09],
    ["finch / site", 0.05],
  ] as const;
  const msg = "three releases, three installs. how am I going to finish the kiosk?";
  const toastAt = b.s[1] + 0.2;
  return (
    <>
      {terms.map(([name, speed], i) => (
        <div key={name} style={appear(t, i * 0.25, 0.5, 30)}>
          <Win box={{ x: 140 + i * 130, y: 80 + i * 130, w: 1240, h: 560 }} title={`${name}                           npm ci`}>
            <div style={{ padding: "40px 50px", fontFamily: mono, fontSize: 44, color: k.text }}>
              <div>$ npm ci</div>
              <div style={{ marginTop: 26, color: k.muted }}>Installing dependencies…</div>
              <div style={{ marginTop: 40, height: 8, borderRadius: 4, background: "#2A3236", width: 1100 }}>
                <div style={{ width: `${Math.min(70, (6 + t * speed * 10)) }%`, height: "100%", borderRadius: 4, background: k.orange }} />
              </div>
            </div>
          </Win>
        </div>
      ))}
      <div style={{ position: "absolute", left: 240, top: 790, width: 1300, padding: "26px 34px", borderRadius: 18, background: "#FFFFFF", boxShadow: "0 30px 70px rgba(0,0,0,0.35)", fontFamily: sans, ...appear(t, toastAt, 0.45, 40) }}>
        <div style={{ display: "flex", alignItems: "center", gap: 14, fontSize: 22, color: "#555" }}>
          <Face who="sam" size={34} /> <b style={{ color: "#1D1C1D" }}>Sam Lee</b> · #engineering
        </div>
        <div style={{ marginTop: 12, fontSize: 32, color: "#1D1C1D" }}>
          {typed(msg, t, toastAt + 0.4, 26)}
          {t < typeEnd(msg, toastAt + 0.4, 26) + 0.4 && <Caret t={t} color="#1D1C1D" />}
        </div>
      </div>
    </>
  );
};

/* 4 · Jay notices. */
export const FriendScene: React.FC<SceneProps> = ({ t, b }) => {
  const a = b.s[0];
  return (
    <>
      <Chat
        box={{ x: 40, y: 30, w: 1840, h: 1020 }}
        t={t}
        channel="jay"
        dm
        msgs={[
          { who: "jay", time: "8:47 AM", at: a + 0.2, text: "hey, saw your message. you ok?" },
          { who: "sam", time: "8:47 AM", at: a + 1.5, text: "honestly? still waiting on installs 😩" },
          { who: "jay", time: "8:47 AM", at: a + 2.9, text: "Try Twiggle. Ask your agent to set it up in Finch.", link: "Twiggle  /  Quickstart  ↗" },
        ]}
      />
      <Cursor t={t} path={[{ t: 0, x: 1300, y: 960 }, { t: a + 3.4, x: 1300, y: 960 }, { t: a + 4.4, x: 760, y: 712 }]} clicks={[a + 4.7]} />
    </>
  );
};

/* 5 · Sam asks her agent to set up Twiggle. */
export const SetupScene: React.FC<SceneProps> = ({ t }) => {
  const text = "Set up Twiggle for this repo.\nConnect my agent and verify setup.";
  const sent = typeEnd(text, 0.3, 30) + 0.45;
  return (
    <>
      <Agent box={{ x: 230, y: 150, w: 1460, h: 640 }} t={t} crumb={"Sam   /   finch"} text={text} at={0.3} sent={sent}>
        <div style={{ padding: "34px 46px", fontFamily: mono, fontSize: 38, color: k.lime, ...appear(t, sent + 0.7, 0.4, 10) }}>✓  Setup verified. Open a new chat in Finch.</div>
      </Agent>
      <div style={{ position: "absolute", left: 0, right: 0, top: 850, display: "flex", justifyContent: "center", ...appear(t, sent + 1.2, 0.4, 14) }}>
        <div style={{ padding: "16px 44px", borderRadius: 40, background: k.panel, color: k.lime, fontFamily: mono, fontSize: 30, whiteSpace: "pre" }}>Agent skill connected   /   MCP also supported</div>
      </div>
      <Cursor t={t} path={[{ t: 0, x: 1100, y: 900 }, { t: sent - 0.6, x: 1600, y: 690 }]} clicks={[sent]} />
    </>
  );
};

/* 6 · One message, three tasks. */
export const PromptScene: React.FC<SceneProps> = ({ t, b }) => {
  const text = "Run in parallel. Separate branches. Test each.\n1. Fix the empty cart crash. Hotfix first.\n2. Add store hours to the mobile API.\n3. Build a fall menu preview for Legal.";
  const sent = Math.min(b.dur - 1.2, typeEnd(text, 0.2, 48) + 0.3);
  return (
    <>
      <Agent box={{ x: 150, y: 120, w: 1620, h: 760 }} t={t} crumb={"Sam   /   new chat"} text={text} at={0.2} sent={sent} cps={48} size={38} />
      <Cursor t={t} path={[{ t: 0, x: 1200, y: 960 }, { t: sent - 0.5, x: 1680, y: 780 }]} clicks={[sent]} />
    </>
  );
};

/* 7 · The pool: an empty start, one workspace per job. */
export const PoolScene: React.FC<SceneProps> = ({ t, b }) => {
  const creating = b.s[1];
  const made = b.s[3] + 1.2;
  const rows: Row[] = t < made
    ? [{ branch: "main", owner: "primary", state: "protected", hl: true }]
    : [
        { branch: "task/checkout", owner: "agent", state: "reserved", at: made },
        { branch: "task/hours", owner: "agent", state: "reserved", at: made + 0.15 },
        { branch: "task/autumn", owner: "agent", state: "reserved", hl: true, at: made + 0.3 },
        { branch: "main", owner: "primary", state: "protected", at: made + 0.45 },
      ];
  const box = { x: 60, y: 120, w: 1800, h: 880 };
  return (
    <>
      <div style={{ position: "absolute", left: 72, top: 50, fontFamily: mono, fontSize: 40, color: "#10231E", ...appear(t, 0, 0.4) }}>$ twiggle ui</div>
      <Dashboard box={box} t={t} pool={t < made ? 0 : 3} idle={0} rows={rows} footer={t < made ? "No slots yet. Press 4 for agent setup." : "Enter for checkout details     w  watch     q  quit"}>
        {t >= creating && t < made + 0.3 && (
          <div style={{ position: "absolute", left: 52, right: 52, top: 480, height: 150, borderRadius: 14, background: k.panel2, display: "flex", alignItems: "center", padding: "0 44px", opacity: Math.min(ease(t, creating, 0.4), 1 - ease(t, made - 0.1, 0.35)) }}>
            <div>
              <div style={{ fontFamily: sans, fontWeight: 700, fontSize: 42 }}>3 tasks waiting</div>
              <div style={{ fontSize: 34, color: k.muted, marginTop: 6 }}>0 available workspaces</div>
            </div>
            <div style={{ flex: 1 }} />
            <div style={{ fontSize: 50, fontWeight: 700, color: k.lime, opacity: t > b.s[3] ? 1 : 0.5 }}>Creating 3{".".repeat(1 + (Math.floor(t * 3) % 3))}</div>
          </div>
        )}
      </Dashboard>
    </>
  );
};

/* 8 · Tests run while Sam finishes the kiosk. */
export const TestsScene: React.FC<SceneProps> = ({ t, b }) => {
  const swap = b.dur - 2.6;
  const done = [2.0, 2.6, 3.1];
  const split = 1 - ease(t, swap, 0.5);
  return (
    <>
      <div style={{ opacity: split }}>
        <Editor box={{ x: 60, y: 160, w: 680, h: 640 }} size={30} lines={kioskLines("16px", <Retype t={t} at={0.9} from="12px" to="32px" />, 21)} />
        <div style={{ position: "absolute", left: 800, top: 50, fontFamily: mono, fontSize: 26, color: "#10231E" }}>$ twiggle ui</div>
        <Dashboard box={{ x: 800, y: 90, w: 1060, h: 520 }} t={t} pool={3} idle={0} footer="Enter for checkout details     w  watch     q  quit"
          rows={[
            { branch: "task/checkout", owner: "agent", state: "reserved" },
            { branch: "task/hours", owner: "agent", state: "reserved" },
            { branch: "task/autumn", owner: "agent", state: "reserved", hl: true },
            { branch: "main", owner: "primary", state: "protected" },
          ]} />
        <div style={{ position: "absolute", left: 800, top: 650, width: 1060, height: 250, borderRadius: 22, background: k.panel, boxShadow: "0 40px 90px rgba(6,24,20,0.45)", padding: "34px 44px", color: k.text }}>
          <div style={{ fontFamily: sans, fontWeight: 700, fontSize: 32 }}>While Sam edits main</div>
          <div style={{ display: "flex", gap: 50, marginTop: 30 }}>
            {([["checkout", k.orange], ["hours", k.blue], ["autumn", k.lime]] as const).map(([name, color], i) => {
              const p = Math.min(1, t / done[i]);
              const ok = t >= done[i];
              return (
                <div key={name} style={{ flex: 1, fontFamily: mono }}>
                  <div style={{ fontSize: 32 }}>{name}</div>
                  <div style={{ marginTop: 14, height: 6, borderRadius: 3, background: "#2A3236" }}>
                    <div style={{ width: `${p * 100}%`, height: "100%", borderRadius: 3, background: ok ? k.lime : color }} />
                  </div>
                  <div style={{ marginTop: 14, fontSize: 26, color: ok ? k.lime : color }}>{ok ? "✓ passed" : "testing…"}</div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
      {t > swap - 0.1 && (
        <div style={{ opacity: ease(t, swap, 0.5), transform: `scale(${lerp(0.98, 1, ease(t, swap, 0.6))})` }}>
          <Editor box={{ x: 70, y: 90, w: 1000, h: 900 }} lines={kioskLines("16px", "32px", 21)} />
          <Kiosk box={{ x: 900, y: 170, w: 960, h: 760 }} gap={16} pad={lerp(12, 32, ease(t, swap + 0.5, 0.8))} />
          <Cursor t={t} path={[{ t: swap, x: 1250, y: 700 }, { t: swap + 1.2, x: 1220, y: 760 }]} />
        </div>
      )}
    </>
  );
};

/* 9 · Changes ready for review. */
export const ReviewScene: React.FC<SceneProps> = ({ t, b }) => {
  const text = "Open separate PRs. Keep autumn in draft. We're good.";
  const typeAt = 0.4;
  const sent = Math.min(b.s[1] - 0.1, typeEnd(text, typeAt, 34) + 0.3);
  const rows = [
    ["Fix empty cart crash", "task/checkout", "Store ops", "Hotfix · today", "Hotfix PR open", "#D9F5BE", "#2D5A12"],
    ["Add mobile store hours", "task/hours", "Mobile QA", "Beta · tomorrow", "Review requested", "#D7E9F8", "#1E4C74"],
    ["Preview autumn menu", "task/autumn", "Legal", "Draft only", "Draft PR saved", "#ECE8E2", "#5B554D"],
  ];
  return (
    <>
      <Win box={{ x: 120, y: 110, w: 1680, h: 860 }} title="finch  /  Pull requests" light>
        <div style={{ padding: "26px 60px", fontFamily: sans, color: "#1E1B18" }}>
          <Heading color="#1E1B18" size={54}>Changes ready for review</Heading>
          <div style={{ marginTop: 30 }}>
            {rows.map(([title, branch, team, before, after, bg, ink], i) => {
              const flip = ease(t, b.s[i], 0.35);
              return (
                <div key={title} style={{ display: "flex", alignItems: "center", height: 124, borderTop: "1px solid #E7E0D5" }}>
                  <div style={{ width: 60, fontSize: 32, color: flip > 0.5 ? "#3E8A1A" : "#9A9188" }}>{flip > 0.5 ? "✓" : "⑂"}</div>
                  <div style={{ width: 700 }}>
                    <div style={{ fontSize: 36, fontWeight: 700 }}>{title}</div>
                    <div style={{ fontFamily: mono, fontSize: 22, color: "#8B8278", marginTop: 4 }}>{branch}</div>
                  </div>
                  <div style={{ width: 380, fontSize: 28, color: "#6D655C" }}>{team}</div>
                  <div style={{ padding: "8px 26px", borderRadius: 24, background: bg, color: ink, fontSize: 26, fontWeight: 600, transform: `scale(${1 + 0.06 * Math.sin(Math.PI * flip)})` }}>{flip > 0.5 ? after : before}</div>
                </div>
              );
            })}
          </div>
          <div style={{ marginTop: 30, height: 96, borderRadius: 14, background: "#191E20", display: "flex", alignItems: "center", padding: "0 30px", fontFamily: mono, fontSize: 32, color: k.text }}>
            {t < sent ? typed(text, t, typeAt, 34) : text}
            {t < sent && <Caret t={t} />}
            <div style={{ flex: 1 }} />
            <div style={{ width: 72, height: 48, borderRadius: 8, background: t >= sent ? "#3A4442" : k.lime, color: k.limeInk, display: "flex", alignItems: "center", justifyContent: "center", fontWeight: 700 }}>↵</div>
          </div>
        </div>
      </Win>
      <Cursor t={t} path={[{ t: 0, x: 900, y: 600 }, { t: sent - 0.5, x: 1700, y: 868 }, { t: sent + 1.2, x: 1500, y: 700 }]} clicks={[sent]} />
    </>
  );
};

/* 10 · One workspace can't be released yet. */
export const PausedScene: React.FC<SceneProps> = ({ t, b }) => {
  const modal = b.s[1] - 0.1;
  const line = ease(t, b.s[2] + 0.4, 0.8);
  return (
    <>
      <Dashboard box={{ x: 60, y: 120, w: 1800, h: 880 }} t={t} pool={3} idle={2} dim={ease(t, modal, 0.5)} footer="Enter for checkout details     w  watch     q  quit"
        rows={[
          { branch: "task/checkout", owner: "pool", state: "available" },
          { branch: "task/hours", owner: "agent", state: "reserved", hl: true },
          { branch: "task/autumn", owner: "pool", state: "available" },
          { branch: "main", owner: "primary", state: "protected" },
        ]}
      />
      {t >= modal && (
        <div style={{ position: "absolute", left: 220, top: 230, width: 1480, height: 640, borderRadius: 24, background: "rgba(16,21,23,0.97)", border: `1px solid ${k.edge}`, padding: "50px 70px", color: k.text, ...appear(t, modal, 0.5, 26) }}>
          <div style={{ fontFamily: mono, fontSize: 32, color: k.muted }}>task/hours</div>
          <Heading color={k.orange} size={80} style={{ marginTop: 10 }}>Release paused</Heading>
          <div style={{ fontFamily: sans, fontWeight: 700, fontSize: 42, marginTop: 18 }}>Git ignores .env. The file is still on disk.</div>
          <div style={{ height: 1, background: "rgba(255,255,255,0.12)", margin: "50px 0 40px" }} />
          <div style={{ display: "flex", fontFamily: mono, fontSize: 30, color: k.muted }}>
            <span style={{ width: 780 }}>task/hours</span>
            <span style={{ opacity: line }}>Next task</span>
          </div>
          <div style={{ display: "flex", alignItems: "center", fontFamily: mono, fontSize: 42, marginTop: 16 }}>
            <span style={{ width: 400 }}>Staging key in</span>
            <span style={{ color: k.orange, width: 150 }}>.env</span>
            <div style={{ width: 200, height: 4, background: k.orange, transform: `scaleX(${line})`, transformOrigin: "0 50%" }} />
            <div style={{ width: 4, height: 60, background: k.orange, opacity: line > 0.95 ? 1 : 0 }} />
            <span style={{ color: k.orange, marginLeft: 30, opacity: ease(t, b.s[2] + 1.1, 0.4) }}>Blocked</span>
          </div>
        </div>
      )}
    </>
  );
};

/* 11 · Approve a private backup; then release. */
export const BackupScene: React.FC<SceneProps> = ({ t, b }) => {
  const click = b.s[1] + 0.7;
  const move = ease(t, click + 0.3, 1.0);
  const done = click + 0.2;
  return (
    <>
      <Card box={{ x: 260, y: 170, w: 1400, h: 720 }}>
        <div style={{ fontSize: 30, color: k.muted, whiteSpace: "pre" }}>finch   /   primary checkout</div>
        <Heading color={t >= done ? k.lime : k.text} size={66} style={{ marginTop: 14 }}>{t >= done ? "Private backup saved" : "Back up this file only?"}</Heading>
        <div style={{ display: "flex", alignItems: "center", marginTop: 26, fontSize: 38 }}>
          $ twiggle sensitive{t >= done ? typed(" set .env", t, done, 20) : ""}
          <div style={{ flex: 1 }} />
          <div style={{ padding: "14px 40px", borderRadius: 10, background: t >= done ? "#3A4442" : k.lime, color: t >= done ? k.text : k.limeInk, fontFamily: sans, fontWeight: 700, fontSize: 30, transform: `scale(${1 - 0.06 * Math.max(0, 1 - Math.abs(t - click) / 0.12)})` }}>{t >= done ? "Approved" : "Approve .env"}</div>
        </div>
        <div style={{ height: 1, background: "rgba(255,255,255,0.12)", margin: "44px 0 30px" }} />
        <div style={{ display: "flex", fontFamily: sans, fontWeight: 600, fontSize: 30, color: k.muted }}>
          <span style={{ width: 760 }}>Workspace</span>
          <span>Private backup</span>
        </div>
        <div style={{ position: "relative", height: 90, marginTop: 20 }}>
          <div style={{ position: "absolute", left: 0, right: 0, top: 44, height: 2, background: "rgba(255,255,255,0.12)" }} />
          <div style={{ position: "absolute", left: lerp(0, 760, move), top: 8, width: 210, height: 74, borderRadius: 8, background: move > 0.5 ? k.lime : k.orange, color: k.limeInk, fontSize: 36, fontWeight: 700, display: "flex", alignItems: "center", justifyContent: "center" }}>.env</div>
          {move > 0.6 && <div style={{ position: "absolute", left: 0, top: 22, fontSize: 32, color: k.lime, opacity: ease(t, click + 1.0, 0.3) }}>file moved</div>}
        </div>
        <div style={{ marginTop: 50, fontSize: 32, color: t >= b.s[2] ? k.lime : k.muted, fontFamily: t >= b.s[2] ? mono : sans, whiteSpace: "pre" }}>
          {t >= b.s[2] ? "✓  Released   ·   .env stays out of the next task" : "Only the approved path will move."}
        </div>
      </Card>
      <Cursor t={t} path={[{ t: 0, x: 900, y: 640 }, { t: click - 0.6, x: 1490, y: 418 }, { t: click + 1.2, x: 1400, y: 520 }]} clicks={[click]} />
    </>
  );
};

/* 12 · One more request from mobile. */
export const TimezoneScene: React.FC<SceneProps> = ({ t, b }) => {
  const pop = b.e[0] + 0.3;
  const text = "Add time zones to the mobile API. Test it.";
  const sent = Math.min(b.dur - 0.6, typeEnd(text, pop + 0.4, 30) + 0.3);
  return (
    <>
      <Chat box={{ x: 40, y: 30, w: 1840, h: 1020 }} t={t} channel="mobile"
        msgs={[
          { who: "noah", time: "9:18 AM", at: 0.2, text: "The hours look good. QA just spotted one thing…" },
          { who: "noah", time: "9:19 AM", at: b.s[0] + 0.3, text: "Denver shows the wrong time. Can we get the store's time zone too?" },
          { who: "sam", time: "9:19 AM", at: b.e[0] - 0.2, text: "on it", react: "🙏 1" },
        ]}
      />
      {t >= pop && (
        <div style={{ position: "absolute", left: 640, top: 660, width: 1000, height: 220, borderRadius: 18, background: k.panel, boxShadow: "0 40px 90px rgba(0,0,0,0.5)", padding: "24px 34px", fontFamily: mono, color: k.text, ...appear(t, pop, 0.4, 30) }}>
          <div style={{ fontSize: 22, color: k.muted, whiteSpace: "pre" }}>Sam   /   Agent</div>
          <div style={{ marginTop: 30, fontSize: 34, display: "flex", alignItems: "center" }}>
            {t < sent ? typed(text, t, pop + 0.4, 30) : text}
            {t < sent && <Caret t={t} />}
            <div style={{ flex: 1 }} />
            <div style={{ width: 70, height: 48, borderRadius: 8, background: t >= sent ? "#3A4442" : k.lime, color: k.limeInk, display: "flex", alignItems: "center", justifyContent: "center", fontWeight: 700 }}>↵</div>
          </div>
        </div>
      )}
      <Cursor t={t} path={[{ t: 0, x: 1200, y: 980 }, { t: Math.max(pop, sent - 0.6), x: 1590, y: 790 }]} clicks={[sent]} show={[pop, b.dur]} />
    </>
  );
};

/* 13 · Which setup fits? */
export const MatchScene: React.FC<SceneProps> = ({ t, b }) => {
  const pick = b.s[1] - 0.2;
  const detail = b.s[2] - 0.2;
  const box = { x: 70, y: 100, w: 1780, h: 880 };
  const apps = [
    ["task/checkout", "apps/register", "Other app"],
    ["task/hours", "services/mobile", "✓ Match"],
    ["task/autumn", "apps/site", "Other app"],
  ];
  const judged = ease(t, pick + 1.2, 0.4);
  const checks = [
    ["package-lock.json", "Unchanged"],
    ["Node environment", "Compatible"],
    ["node_modules", "Already present"],
  ];
  const reserved = b.s[3];
  return (
    <>
      <div style={{ opacity: 1 - ease(t, pick, 0.45) }}>
        <Dashboard box={{ x: 60, y: 120, w: 1800, h: 880 }} t={t} pool={3} idle={3} footer="Enter for checkout details     w  watch     q  quit"
          rows={[
            { branch: "task/checkout", owner: "pool", state: "available" },
            { branch: "task/hours", owner: "pool", state: "available", hl: true },
            { branch: "task/autumn", owner: "pool", state: "available" },
            { branch: "main", owner: "primary", state: "protected" },
          ]}
        />
      </div>
      {t >= pick && t < detail + 0.6 && (
        <div style={{ opacity: Math.min(ease(t, pick, 0.45), 1 - ease(t, detail, 0.5)) }}>
          <Card box={box}>
            <div style={{ fontSize: 30, color: k.muted, whiteSpace: "pre" }}>Twiggle   /   Workspace selection</div>
            <Heading size={70} style={{ marginTop: 14 }}>Which setup fits?</Heading>
            <div style={{ fontSize: 36, color: k.blue, marginTop: 20, whiteSpace: "pre" }}>New task   →   services/mobile   /   store time zone</div>
            <div style={{ marginTop: 44 }}>
              {apps.map(([branch, app, verdict]) => {
                const match = verdict.startsWith("✓");
                const on = match ? judged : 0;
                return (
                  <div key={branch} style={{ display: "flex", alignItems: "center", height: 100, marginBottom: 14, padding: "0 40px", borderRadius: 10, background: on > 0.5 ? k.lime : k.panel2, color: on > 0.5 ? k.limeInk : k.text, fontSize: 38, opacity: match ? 1 : lerp(1, 0.55, judged) }}>
                    <span style={{ width: 520 }}>{branch}</span>
                    <span style={{ width: 640, color: on > 0.5 ? k.limeInk : k.muted }}>{app}</span>
                    <span style={{ fontWeight: 700 }}>{judged > 0.5 ? verdict : "available"}</span>
                  </div>
                );
              })}
            </div>
            <div style={{ marginTop: 30, fontSize: 32, color: k.lime, ...appear(t, pick + 1.6, 0.4, 8) }}>Reusing the hours workspace for task/timezone</div>
          </Card>
        </div>
      )}
      {t >= detail && (
        <div style={appear(t, detail, 0.5, 20)}>
          <Card box={box}>
            <div style={{ fontSize: 32, color: k.muted }}>services/mobile</div>
            <div style={{ display: "flex", alignItems: "center", marginTop: 14 }}>
              <Heading size={74}>{t >= reserved ? "task/timezone" : "task/hours"}</Heading>
              <div style={{ flex: 1 }} />
              <div style={{ padding: "14px 60px", borderRadius: 40, background: t >= reserved ? k.lime : k.panel2, color: t >= reserved ? k.limeInk : k.text, fontSize: 38, fontWeight: 700 }}>{t >= reserved ? "reserved" : "available"}</div>
            </div>
            <div style={{ marginTop: 34 }}>
              {checks.map(([what, ok], i) => (
                <div key={what} style={{ display: "flex", alignItems: "center", height: 92, borderTop: "1px solid rgba(255,255,255,0.1)", fontSize: 40 }}>
                  <span style={{ flex: 1 }}>{what}</span>
                  <span style={{ width: 520, color: k.lime, ...appear(t, detail + 0.6 + i * 0.55, 0.35, 0) }}>✓   {ok}</span>
                </div>
              ))}
            </div>
            <div style={{ marginTop: 30, height: 190, borderRadius: 14, background: k.panel2, padding: "34px 40px", fontSize: 38, position: "relative" }}>
              <div>$ {t >= reserved + 0.3 ? typed("npm test", t, reserved + 0.3, 14) : ""}</div>
              <div style={{ position: "absolute", right: 60, top: 36, color: k.lime, fontSize: 32, ...appear(t, detail + 2.3, 0.4, 0) }}>Install skipped</div>
              <div style={{ marginTop: 22, color: k.lime, whiteSpace: "pre", ...appear(t, reserved + 1.4, 0.4, 6) }}>✓  Store time zone      pass 1     fail 0</div>
            </div>
          </Card>
        </div>
      )}
    </>
  );
};

/* 14 · Ready for review, no reinstall. */
export const DoneScene: React.FC<SceneProps> = ({ t, b }) => (
  <Chat box={{ x: 40, y: 30, w: 1840, h: 1020 }} t={t} channel="mobile"
    msgs={[
      { who: "sam", time: "9:20 AM", at: 0.3, text: "Time zone fix is ready for review. Same workspace, clean branch." },
      { who: "noah", time: "9:20 AM", at: b.s[0] + 0.9, text: "already?!" },
      { who: "sam", time: "9:20 AM", at: b.s[1] + 0.2, text: "didn't even have to reinstall 😅", react: "⚡ 2" },
    ]}
  />
);

/* 15 · The pitch. */
export const EndScene: React.FC<SceneProps> = ({ t, b }) => (
  <div style={{ position: "absolute", inset: 0, background: "#111517", display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", fontFamily: sans, opacity: ease(t, 0, 0.6) }}>
    <Heading color={k.lime} size={150} style={{ ...appear(t, 0.3, 0.6, 20) }}>Twiggle</Heading>
    <div style={{ marginTop: 30, fontSize: 56, fontWeight: 700, color: "#F1F2EE", textAlign: "center", lineHeight: 1.3, letterSpacing: -1.5 }}>
      <div style={appear(t, b.s[0], 0.5, 14)}>Give your agents the work.</div>
      <div style={appear(t, b.s[1], 0.5, 14)}>Let Twiggle handle the workspaces.</div>
    </div>
    <div style={{ marginTop: 60, padding: "18px 50px", borderRadius: 10, background: k.lime, color: k.limeInk, fontFamily: mono, fontWeight: 700, fontSize: 44, ...appear(t, b.s[2], 0.5, 14) }}>$ twiggle demo</div>
    <div style={{ marginTop: 22, fontSize: 26, color: "#9BA39F", ...appear(t, b.s[2] + 0.3, 0.5, 8) }}>Try it locally after installation  ·  github.com/nayajunischal/twiggle</div>
  </div>
);

export const SCENES: Record<string, React.FC<SceneProps>> = {
  kiosk: KioskScene, requests: RequestsScene, installs: InstallsScene, friend: FriendScene, setup: SetupScene,
  prompt: PromptScene, pool: PoolScene, tests: TestsScene, review: ReviewScene, paused: PausedScene,
  backup: BackupScene, timezone: TimezoneScene, match: MatchScene, done: DoneScene, end: EndScene,
};
