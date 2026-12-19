import React from "react";
import { AbsoluteFill, Img, interpolate, staticFile, useCurrentFrame } from "remotion";
import { easeInOut, progress, typingEnd } from "./anim";
import { Chat } from "./components/Chat";
import { Editor } from "./components/Editor";
import { BranchDiagram, Browser, Camera, Captions, Cursor, Headline, Notification, Paper, Scene, Squirrel, Wordmark } from "./components/Bits";
import { Soundtrack, type Sfx } from "./components/Soundtrack";
import { Terminal, type TermLine } from "./components/Terminal";
import { Tui, rowOf } from "./components/Tui";
import { Chip, Window } from "./components/Window";
import {
  deps,
  fixDiff,
  fixHash,
  fixSubject,
  json,
  mainStatus,
  receipt,
  story,
  testNames,
  testSummary,
  tilde,
  ui,
  unfinished,
  unfinishedStart,
} from "./data";
import { color, font } from "./theme";
import { main as T, within } from "./timeline";

const c = T.cues;
const W = 1920;

// ── Scene boundaries (absolute frames), all derived from the narration ──
const S = {
  hook: [0, c.m2.from - 2],
  mess: [c.m2.from - 2, c.m3.from - 4],
  ask: [c.m3.from - 4, c.m5.from - 8],
  work: [c.m5.from - 8, c.m7.from - 6],
  three: [c.m7.from - 6, c.m8.from - 8],
  board: [c.m8.from - 8, c.m9.from - 6],
  review: [c.m9.from - 6, c.m10.from - 6],
  benefit: [c.m10.from - 6, c.m11.from - 4],
  reuse: [c.m11.from - 4, c.m12.from - 6],
  cta: [c.m12.from - 6, T.total],
} as const;

export const Main: React.FC = () => {
  return (
    <AbsoluteFill style={{ background: color.paper }}>
      <Paper />
      <Scene from={S.hook[0]} to={S.hook[1]} lift={false}>
        <Hook />
      </Scene>
      <Scene from={S.mess[0]} to={S.mess[1]}>
        <Mess />
      </Scene>
      <Scene from={S.ask[0]} to={S.ask[1]}>
        <Ask />
      </Scene>
      <Scene from={S.work[0]} to={S.work[1]}>
        <Work />
      </Scene>
      <Scene from={S.three[0]} to={S.three[1]}>
        <Three />
      </Scene>
      <Scene from={S.board[0]} to={S.board[1]}>
        <Board />
      </Scene>
      <Scene from={S.review[0]} to={S.review[1]}>
        <Review />
      </Scene>
      <Scene from={S.benefit[0]} to={S.benefit[1]}>
        <Benefit />
      </Scene>
      <Scene from={S.reuse[0]} to={S.reuse[1]}>
        <Reuse />
      </Scene>
      <Scene from={S.cta[0]} to={S.cta[1] + 12}>
        <Cta />
      </Scene>
      <Captions timeline={T} />
      <Soundtrack timeline={T} cut="main" sfx={SFX} />
    </AbsoluteFill>
  );
};

// Typing in the hook stops when the bug lands and resumes in "you keep typing".
const TYPE_FROM = 14;
const BUG_AT = c.m1.sentences[1].from;
const RESUME_AT = c.m6.from;
const claudeLines = json(receipt.claude);
const workCmd = `twiggle work claude ${receipt.claude.branch} --compact`;
const testCmd = `twiggle run ${receipt.claude.lease} -- npm test`;

const diffTone = (l: string): TermLine["tone"] =>
  l.startsWith("+") && !l.startsWith("+++") ? "add" : l.startsWith("-") && !l.startsWith("---") ? "del" : "muted";

const SFX: Sfx[] = [
  { at: BUG_AT, name: "notify", volume: 0.3 },
  { at: c.m3.from - 6, name: "whoosh", volume: 0.18 },
  { at: typingEnd(story.prompt, c.m3.from + 4, 60) + 4, name: "click", volume: 0.35 },
  { at: c.m5.from + 34, name: "pop", volume: 0.15 },
  { at: within(c.m5, 0, 0.92) + 30, name: "success", volume: 0.16 },
  { at: c.m8.from - 4, name: "whoosh", volume: 0.12 },
  { at: c.m9.from + 8, name: "pop", volume: 0.15 },
  { at: c.m12.from - 6, name: "whoosh", volume: 0.14 },
];

// ── 0–4s: you're mid-feature; a bug report lands ──
const Hook: React.FC = () => (
  <Camera keys={[{ at: 0, scale: 1.0 }, { at: S.hook[1], scale: 1.05, y: 10 }]}>
    <Window
      title="public/style.css — finch"
      width={1280}
      height={400}
      style={{ left: (W - 1280) / 2, top: 250 }}
      label={<Chip tone="ink" size={15}>main</Chip>}
    >
      <Editor lines={unfinished} startLine={unfinishedStart} typeFrom={TYPE_FROM} pauseAt={BUG_AT + 4} fontSize={23} cps={24} />
    </Window>
    <div style={{ position: "absolute", left: 320, top: 190 }}>
      <MiniLabel at={6}>Your unfinished feature · uncommitted</MiniLabel>
    </div>
    <div style={{ position: "absolute", right: 150, top: 96 }}>
      <Notification at={BUG_AT} name={story.teammate} text={story.bug} width={610} />
    </div>
  </Camera>
);

const MiniLabel: React.FC<{ at: number; children: React.ReactNode; size?: number }> = ({ at, children, size = 24 }) => {
  const frame = useCurrentFrame();
  const o = progress(frame, at, 12);
  return (
    <div style={{ opacity: o, translate: `0 ${(1 - o) * 10}px`, fontFamily: font.mono, fontSize: size, color: color.inkSoft, letterSpacing: 0.2 }}>
      {children}
    </div>
  );
};

// ── 4–11s: the usual options, piling up ──
const Mess: React.FC = () => {
  const frame = useCurrentFrame();
  const s = c.m2.sentences;
  const shake = frame > s[3].from + 40 ? Math.sin(frame * 1.7) * interpolate(frame, [s[3].from + 40, s[3].to], [0, 2.2], { extrapolateRight: "clamp" }) : 0;
  const npmProgress = interpolate(frame, [s[3].from + 30, s[3].to + 20], [0.04, 0.31], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const cards: { at: number; x: number; y: number; r: number; lines: TermLine[]; title: string }[] = [
    {
      at: s[1].from,
      x: 250,
      y: 250,
      r: -2.5,
      title: "Stash your changes?",
      lines: [
        { cmd: true, text: "git stash", at: s[1].from + 2 },
        { text: "Saved working directory and index state", at: s[1].from + 16, tone: "muted" },
        { text: `WIP on main: ${receipt.claude.base.slice(0, 7)} Order rail with ticket cups`, at: s[1].from + 16, tone: "muted" },
      ],
    },
    {
      at: s[2].from,
      x: 760,
      y: 340,
      r: 1.8,
      title: "Switch branches?",
      lines: [
        { cmd: true, text: "git switch -c fix/iced-cup", at: s[2].from + 2 },
        { text: "Switched to a new branch 'fix/iced-cup'", at: s[2].from + 22, tone: "muted" },
      ],
    },
    {
      at: s[3].from,
      x: 470,
      y: 470,
      r: -1.2,
      title: "Clone it again and reinstall?",
      lines: [
        { cmd: true, text: "git clone ~/Code/finch ~/Code/finch-2", at: s[3].from + 2 },
        { text: "Cloning into '/home/sam/Code/finch-2'...", at: s[3].from + 26, tone: "muted" },
        { cmd: true, text: "cd ~/Code/finch-2 && npm install", at: s[3].from + 32 },
      ],
    },
  ];
  return (
    <AbsoluteFill style={{ translate: `${shake}px 0` }}>
      <div style={{ position: "absolute", left: 160, top: 110 }}>
        <Headline at={s[0].from - 4} text="Now what?" size={92} />
      </div>
      {cards.map((card, i) => {
        const p = progress(frame, card.at - 4, 14);
        return (
          <div key={i} style={{ position: "absolute", left: card.x, top: card.y, opacity: p, rotate: `${card.r * p}deg`, translate: `0 ${(1 - p) * 40}px` }}>
            <Window title={card.title} dark width={900} height={i === 2 ? 290 : 210}>
              <Terminal lines={card.lines} fontSize={23} padding={24} cps={46} />
              {i === 2 && frame > s[3].from + 52 ? (
                <div style={{ position: "absolute", left: 24, right: 24, bottom: 30, fontFamily: font.mono, fontSize: 21, color: color.terminalMuted }}>
                  <div style={{ height: 14, borderRadius: 7, background: "#3A4143", overflow: "hidden" }}>
                    <div style={{ width: `${npmProgress * 100}%`, height: "100%", background: color.terminalMuted }} />
                  </div>
                  <div style={{ marginTop: 10 }}>{"⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[Math.floor(frame / 3) % 10]} reify: timing reifyNode:node_modules/express</div>
                </div>
              ) : null}
            </Window>
          </div>
        );
      })}
    </AbsoluteFill>
  );
};

// ── 11–17s: ask your agent; Twiggle gives the task its own branch and folder ──
const Ask: React.FC = () => {
  const frame = useCurrentFrame();
  const split = progress(frame, c.m4.from - 6, 24, easeInOut);
  const chatX = interpolate(split, [0, 1], [(W - 1000) / 2, 110]);
  const chatW = interpolate(split, [0, 1], [1000, 760]);
  const typeAt = c.m3.from + 4;
  const branchAt = within(c.m4, 0, 0.42);
  return (
    <AbsoluteFill>
      <Window title="Agent chat · finch" width={chatW} height={330} style={{ left: chatX, top: 300 }}>
        <Chat
          fontSize={27}
          cps={60}
          messages={[
            { role: "you", text: story.prompt, at: typeAt },
            {
              role: "agent",
              text: "On it, in a workspace of its own.",
              at: c.m4.from + 30,
            },
          ]}
        />
      </Window>
      <Cursor
        path={[
          { at: typeAt, x: 1200, y: 760 },
          { at: typingEnd(story.prompt, typeAt, 60), x: (W - 1000) / 2 + 900, y: 600 },
          { at: typingEnd(story.prompt, typeAt, 60) + 4, x: (W - 1000) / 2 + 900, y: 600, click: true },
        ]}
        hideAfter={typingEnd(story.prompt, typeAt, 60) + 22}
      />
      <div style={{ position: "absolute", left: 960, top: 150, opacity: split, display: "flex", alignItems: "center", gap: 22 }}>
        <Squirrel size={150} />
        <Wordmark size={64} />
      </div>
      <div style={{ position: "absolute", left: 930, top: 360, opacity: split }}>
        <BranchDiagram
          at={c.m4.from + 4}
          width={900}
          fontSize={28}
          mainLabel="main"
          mainDetail={`${tilde("/home/sam/Code/finch")} · your folder`}
          branches={[{ name: receipt.claude.branch, detail: tilde(receipt.claude.path), at: branchAt }]}
        />
      </div>
    </AbsoluteFill>
  );
};

// ── 17–26s: the agent works in its folder; you keep typing in yours ──
const Work: React.FC = () => {
  const frame = useCurrentFrame();
  const m5 = c.m5;
  const at0 = m5.from - 2;
  const jsonAt = typingEnd(workCmd, at0, 46) + 4;
  const fixAt = within(m5, 0, 0.42);
  const testAt = within(m5, 0, 0.78);
  const testOut = typingEnd(testCmd, testAt, 60) + 6;
  const lines: TermLine[] = [
    { cmd: true, text: workCmd, at: at0 },
    ...claudeLines.map((text, i) => ({
      text,
      at: jsonAt + i * 2,
      mark: text.includes('"branch"') ? { text: receipt.claude.branch, at: jsonAt + 16 } : undefined,
    })),
    { cmd: true, text: "git diff -U0", at: fixAt },
    ...fixDiff.map((text, i) => ({ text, at: fixAt + 14 + i, tone: diffTone(text) })),
    { cmd: true, text: testCmd, at: testAt },
    ...testNames.map((text, i) => ({ text, at: testOut + i * 4, tone: "muted" as const })),
    { text: "⋮", at: testOut + 12, tone: "muted" },
    ...testSummary.map((text) => ({
      text,
      at: testOut + 14,
      tone: (text.includes("fail") ? "muted" : "ok") as TermLine["tone"],
      mark: text.startsWith("# pass") ? { text, at: testOut + 20 } : undefined,
    })),
  ];
  // The agent's terminal starts centered; on "Meanwhile" it moves right and
  // your editor slides in beside it.
  const split = progress(frame, c.m6.from - 8, 22, easeInOut);
  const termLeft = interpolate(split, [0, 1], [(W - 1040) / 2, 840]);
  const termWidth = interpolate(split, [0, 1], [1040, 1000]);
  const editorX = interpolate(split, [0, 1], [-760, 90]);
  const statusAt = c.m6.sentences[1].from;
  return (
    <AbsoluteFill>
      <div style={{ position: "absolute", left: editorX, top: 126, opacity: split }}>
        <MiniLabel at={S.work[0]} size={22}>Your folder · {tilde("/home/sam/Code/finch")}</MiniLabel>
      </div>
      <Window
        title="public/style.css — finch"
        width={720}
        height={540}
        style={{ left: editorX, top: 190, opacity: split }}
        label={<Chip tone="ink" size={14}>main</Chip>}
      >
        <Editor
          lines={unfinished}
          startLine={unfinishedStart}
          typeFrom={TYPE_FROM}
          pauseAt={BUG_AT + 4}
          resumeAt={RESUME_AT}
          fontSize={20}
          cps={24}
        />
      </Window>
      <div style={{ position: "absolute", left: termLeft, top: 126 }}>
        <MiniLabel at={S.work[0]} size={22}>Agent's folder · {tilde(receipt.claude.path).replace(/(.{34}).+/, "$1…")}</MiniLabel>
      </div>
      <Window title={`agent · ${receipt.claude.branch}`} dark width={termWidth} height={730} style={{ left: termLeft, top: 190 }}>
        <Terminal lines={lines} fontSize={20} maxLines={19} padding={26} cps={46} />
      </Window>
      <div style={{ position: "absolute", left: 90, top: 760, width: 720, opacity: progress(frame, statusAt - 4, 10) }}>
        <Window title="~/Code/finch" dark width={720} height={150}>
          <Terminal
            fontSize={20}
            padding={20}
            lines={[
              { cmd: true, text: "git status --short", at: statusAt - 2 },
              { text: mainStatus, at: statusAt + 18, tone: "plain", mark: { text: mainStatus.trim(), at: statusAt + 24 } },
            ]}
          />
        </Window>
      </div>
    </AbsoluteFill>
  );
};

// ── 26–31s: three tasks at once, each in its own space ──
const Three: React.FC = () => {
  const frame = useCurrentFrame();
  const [s0, s1, s2] = c.m7.sentences;
  return (
    <AbsoluteFill>
      <div style={{ position: "absolute", left: 0, right: 0, top: 140, display: "flex", justifyContent: "center" }}>
        <Headline at={s0.from - 4} text="Need more help?" size={64} />
      </div>
      {story.tasks.map((t, i) => {
        const at = s0.to - 6 + i * 7;
        const p = progress(frame, at, 16);
        const x = 110 + i * 580;
        return (
          <div key={t.client} style={{ position: "absolute", left: x, top: 280, opacity: p, translate: `0 ${(1 - p) * 50}px` }}>
            <Window title={t.client} width={540} height={390}>
              <Chat
                fontSize={24}
                cps={52}
                messages={[
                  { role: "you", text: t.prompt, at: s1.from + i * 6 },
                  {
                    role: "agent",
                    text: "Reserved a workspace:",
                    at: s2.from + i * 9,
                    lines: [`\`${t.receipt.branch}\``, `\`${tilde(t.receipt.path).replace(/^(~\/Code\/\.twiggle-)[0-9a-f]+\//, "$1…/")}\``],
                    lineGap: 8,
                  },
                ]}
              />
            </Window>
          </div>
        );
      })}
    </AbsoluteFill>
  );
};

// ── 32–36s: the real dashboard ──
const Board: React.FC = () => {
  const frame = useCurrentFrame();
  const m8 = c.m8;
  const steps = [
    { at: S.board[0], screen: ui.empty },
    { at: S.board[0] + 10, screen: ui.one },
    { at: S.board[0] + 18, screen: ui.two },
    { at: S.board[0] + 26, screen: ui.three },
    { at: m8.sentences[1].from - 2, screen: ui.mainSelected },
  ];
  const current = [...steps].reverse().find((s) => frame >= s.at) ?? steps[0];
  const mainRow = rowOf(ui.mainSelected, "protected");
  const ring = progress(frame, m8.sentences[1].from + 4, 12);
  return (
    <Camera
      keys={[
        { at: S.board[0], scale: 0.98 },
        { at: m8.from + 10, scale: 1.0 },
        { at: m8.sentences[0].to - 6, scale: 1.22, x: 60, y: 30 },
        { at: S.board[1], scale: 1.26, x: 60, y: 10 },
      ]}
    >
      <Window title="twiggle ui — finch" dark width={1420} height={660} style={{ left: (W - 1420) / 2, top: 170 }}>
        <div style={{ padding: "18px 24px" }}>
          <Tui screen={current.screen} fontSize={24} rows={[0, 18]} ring={frame >= m8.sentences[1].from ? [{ row: mainRow, opacity: ring, tone: color.leaf }] : []} />
        </div>
      </Window>
    </Camera>
  );
};

// ── 36–40s: the fix, in the agent's preview, saved on its branch ──
const Review: React.FC = () => {
  const frame = useCurrentFrame();
  const wipe = progress(frame, c.m9.from + 6, 22, easeInOut);
  const bw = 1360;
  const left = (W - bw) / 2;
  // Theo's iced latte card in the 1280×800 screenshot, centered near (605, 377).
  const zoomAt = c.m9.from + 34;
  const s = bw / 1280;
  return (
    <AbsoluteFill>
      <Camera
        keys={[
          { at: S.review[0], scale: 1 },
          { at: zoomAt, scale: 1 },
          { at: zoomAt + 36, scale: 2.1, x: -(left + 605 * s - W / 2) * 2.1, y: -(148 + 377 * s - 540) * 2.1 + 30 },
          { at: S.review[1], scale: 2.2, x: -(left + 605 * s - W / 2) * 2.2, y: -(148 + 377 * s - 540) * 2.2 + 30 },
        ]}
      >
        <Browser src="recordings/finch-main.png" url={wipe < 0.5 ? "Finch preview · main" : `Finch preview · ${receipt.claude.branch}`} width={bw} style={{ left, top: 100 }}>
          <div style={{ position: "absolute", inset: 0, clipPath: `inset(0 ${(1 - wipe) * 100}% 0 0)` }}>
            <Img src={staticFile("recordings/finch-task.png")} style={{ width: "100%", height: "100%", display: "block" }} />
          </div>
          <div style={{ position: "absolute", top: 0, bottom: 0, left: `${wipe * 100}%`, width: 4, background: color.leaf, opacity: wipe > 0 && wipe < 1 ? 1 : 0 }} />
        </Browser>
      </Camera>
      <div style={{ position: "absolute", left: 0, right: 0, top: 46, display: "flex", justifyContent: "center", gap: 18 }}>
        <div style={{ opacity: 1 - progress(frame, c.m9.from + 6, 10) }}>
          <Chip tone="muted" size={22}>main · still shows the hot cup</Chip>
        </div>
      </div>
      <div style={{ position: "absolute", left: 0, right: 0, top: 46, display: "flex", justifyContent: "center", opacity: progress(frame, c.m9.from + 22, 12) }}>
        <div style={{ padding: 10, borderRadius: 999, background: color.paper, boxShadow: "0 8px 30px rgba(32,36,38,0.12)" }}>
          <Chip tone="leaf" size={24}>
            {receipt.claude.branch} · {fixHash} {fixSubject}
          </Chip>
        </div>
      </div>
    </AbsoluteFill>
  );
};


// ── 40–43s: what you stop doing ──
const Benefit: React.FC = () => {
  const [s0, s1] = c.m10.sentences;
  return (
    <AbsoluteFill style={{ justifyContent: "center", paddingLeft: 260 }}>
      <Headline at={s0.from - 4} text="No stashing." size={120} />
      <div style={{ height: 18 }} />
      <Headline at={s1.from - 4} text="No juggling branches." size={120} />
    </AbsoluteFill>
  );
};

// ── 43–46s: the next task reuses the prepared folder ──
const Reuse: React.FC = () => {
  const m11 = c.m11;
  const at0 = S.reuse[0] + 2;
  const nextCmd = `twiggle work claude ${receipt.next.branch} --compact`;
  const depsCmd = `twiggle deps ${receipt.next.lease}`;
  const j1 = typingEnd(nextCmd, at0, 90) + 3;
  const d0 = within(m11, 0, 0.55);
  const d1 = typingEnd(depsCmd, d0, 90) + 3;
  const lines: TermLine[] = [
    { cmd: true, text: nextCmd, at: at0 },
    ...json(receipt.next).map((text, i) => ({
      text,
      at: j1 + i,
      mark: text.includes('"action"') ? { text: '"reused"', at: within(m11, 0, 0.42) } : undefined,
    })),
    { cmd: true, text: depsCmd, at: d0 },
    ...json(deps.next).map((text, i) => ({
      text,
      at: d1 + i,
      mark: text.includes('"action"') ? { text: '"reused"', at: d1 + 8 } : undefined,
    })),
  ];
  return (
    <AbsoluteFill>
      <div style={{ position: "absolute", left: 250, top: 100 }}>
        <MiniLabel at={S.reuse[0]} size={26}>The next task · same prepared folder, dependencies already installed</MiniLabel>
      </div>
      <Window title={`agent · ${receipt.next.branch}`} dark width={1420} height={680} style={{ left: 250, top: 170 }}>
        <Terminal lines={lines} fontSize={24} maxLines={17} padding={30} cps={90} />
      </Window>
    </AbsoluteFill>
  );
};

// ── 46–55s: the call to action ──
const Cta: React.FC = () => {
  const frame = useCurrentFrame();
  const [s0, s1, s2] = c.m12.sentences;
  const logo = progress(frame, s0.from - 6, 16);
  const card = progress(frame, s1.from - 2, 14);
  const prompt = story.setupPrompt.join(" ");
  const typedChars = Math.max(0, Math.floor(((frame - (s1.from + 6)) / 30) * 110));
  return (
    <AbsoluteFill>
      <div style={{ position: "absolute", left: 150, top: 250, opacity: logo, translate: `0 ${(1 - logo) * 20}px` }}>
        <Squirrel size={330} />
        <div style={{ marginTop: 26 }}>
          <Wordmark size={108} />
        </div>
        <div style={{ marginTop: 22, width: 640, fontFamily: font.sans, fontSize: 32, lineHeight: 1.35, color: color.inkSoft, opacity: progress(frame, s0.to, 14) }}>
          {story.tagline}
        </div>
      </div>
      <div style={{ position: "absolute", left: 910, top: 250, opacity: card, translate: `0 ${(1 - card) * 30}px` }}>
        <div style={{ fontFamily: font.sans, fontWeight: 700, fontSize: 30, color: color.ink, marginBottom: 18 }}>
          Paste one prompt into Claude Code, Codex or OpenCode
        </div>
        <Window title="Agent chat · your project" width={860} height={250} style={{ position: "relative" }}>
          <div style={{ padding: 30, fontFamily: font.mono, fontSize: 23, lineHeight: 1.6, color: color.ink, whiteSpace: "pre-wrap" }}>
            {prompt.slice(0, typedChars)}
            <span style={{ color: color.inkSoft }}>{typedChars >= prompt.length ? " …" : ""}</span>
          </div>
        </Window>
        <div style={{ marginTop: 34, display: "flex", alignItems: "center", gap: 18, opacity: progress(frame, s2.from - 4, 12) }}>
          <Chip tone="leaf" size={24}>Your agent sets it up</Chip>
          <span style={{ fontFamily: font.mono, fontWeight: 700, fontSize: 28, color: color.ink }}>{story.repoUrl}</span>
        </div>
      </div>
    </AbsoluteFill>
  );
};
