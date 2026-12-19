import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { progress, typingEnd } from "./anim";
import { BranchDiagram, Captions, Notification, Paper, Scene, Squirrel, Wordmark } from "./components/Bits";
import { Chat } from "./components/Chat";
import { Editor } from "./components/Editor";
import { Soundtrack, type Sfx } from "./components/Soundtrack";
import { Terminal, type TermLine } from "./components/Terminal";
import { Chip, Window } from "./components/Window";
import { receipt, story, testSummary, unfinished, unfinishedStart } from "./data";
import { color, font } from "./theme";
import { teaser as T, within } from "./timeline";

// 15 seconds, square, for social feeds: hook, the ask, the payoff, the name.
const c = T.cues;
const BUG_AT = within(c.t1, 0, 0.55);
const S = {
  hook: [0, c.t2.from - 2],
  ask: [c.t2.from - 2, c.t3.from - 6],
  keep: [c.t3.from - 6, c.t4.from - 12],
  end: [c.t4.from - 12, T.total],
} as const;

const SFX: Sfx[] = [
  { at: BUG_AT, name: "notify", volume: 0.3 },
  { at: c.t2.from - 4, name: "whoosh", volume: 0.15 },
  { at: c.t4.from - 12, name: "whoosh", volume: 0.14 },
];

export const Teaser: React.FC = () => (
  <AbsoluteFill>
    <Paper />
    <Scene from={S.hook[0]} to={S.hook[1]} lift={false}>
      <Window title="public/style.css — finch" width={1000} height={420} style={{ left: 40, top: 470 }} label={<Chip size={15}>main</Chip>}>
        <Editor lines={unfinished} startLine={unfinishedStart} typeFrom={6} pauseAt={BUG_AT + 4} fontSize={20} cps={28} />
      </Window>
      <div style={{ position: "absolute", left: 60, top: 150 }}>
        <Notification at={BUG_AT} name={story.teammate} text={story.bug} width={960} fontSize={32} />
      </div>
    </Scene>
    <Scene from={S.ask[0]} to={S.ask[1]}>
      <Window title="Agent chat · finch" width={1000} height={260} style={{ left: 40, top: 110 }}>
        <Chat fontSize={28} cps={90} messages={[{ role: "you", text: story.prompt, at: c.t2.from }]} />
      </Window>
      <div style={{ position: "absolute", left: 60, top: 440, display: "flex", alignItems: "center", gap: 18 }}>
        <Squirrel size={110} />
        <Wordmark size={52} />
      </div>
      <div style={{ position: "absolute", left: 40, top: 560 }}>
        <BranchDiagram
          at={c.t2.sentences[1].from - 2}
          width={1000}
          fontSize={28}
          mainLabel="main"
          mainDetail="your folder"
          branches={[{ name: receipt.claude.branch, detail: "its own folder", at: within(c.t2, 1, 0.5) }]}
        />
      </div>
    </Scene>
    <Scene from={S.keep[0]} to={S.keep[1]}>
      <Keep />
    </Scene>
    <Scene from={S.end[0]} to={S.end[1] + 12}>
      <End />
    </Scene>
    <Captions timeline={T} bottom={60} fontSize={40} maxWidth={960} />
    <Soundtrack timeline={T} cut="teaser" sfx={SFX} music={0.26} />
  </AbsoluteFill>
);

const Keep: React.FC = () => {
  const at0 = S.keep[0];
  const cmd = `twiggle run ${receipt.claude.lease} -- npm test`;
  const out = typingEnd(cmd, at0, 120) + 2;
  const lines: TermLine[] = [
    { cmd: true, text: cmd, at: at0 },
    { text: "⋮", at: out, tone: "muted" },
    ...testSummary.map((text) => ({
      text,
      at: out + 2,
      tone: (text.includes("fail") ? "muted" : "ok") as TermLine["tone"],
      mark: text.startsWith("# pass") ? { text, at: out + 8 } : undefined,
    })),
  ];
  return (
    <AbsoluteFill>
      <Window title={`agent · ${receipt.claude.branch}`} dark width={1000} height={300} style={{ left: 40, top: 70 }}>
        <Terminal lines={lines} fontSize={22} padding={24} cps={120} />
      </Window>
      <Window title="public/style.css — finch" width={1000} height={420} style={{ left: 40, top: 420 }} label={<Chip size={15}>main</Chip>}>
        <Editor lines={unfinished} startLine={unfinishedStart} typeFrom={6} pauseAt={BUG_AT + 4} resumeAt={c.t3.from - 4} fontSize={20} cps={28} />
      </Window>
    </AbsoluteFill>
  );
};

const End: React.FC = () => {
  const frame = useCurrentFrame();
  const at = S.end[0];
  return (
    <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", flexDirection: "column", gap: 20 }}>
      <div style={{ opacity: progress(frame, at, 14), display: "flex", flexDirection: "column", alignItems: "center", gap: 16 }}>
        <Squirrel size={300} />
        <Wordmark size={100} />
      </div>
      <div style={{ opacity: progress(frame, at + 24, 14), width: 860, textAlign: "center", fontFamily: font.sans, fontSize: 38, lineHeight: 1.35, color: color.inkSoft }}>
        {story.tagline}
      </div>
      <div style={{ opacity: progress(frame, at + 40, 14), marginTop: 18, fontFamily: font.mono, fontSize: 30, color: color.ink }}>{story.repoUrl}</div>
    </AbsoluteFill>
  );
};
