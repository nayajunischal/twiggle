import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { progress, typingEnd } from "./anim";
import { BranchDiagram, Camera, Captions, Headline, Notification, Paper, Scene, Squirrel, Wordmark } from "./components/Bits";
import { Chat } from "./components/Chat";
import { Editor } from "./components/Editor";
import { Soundtrack, type Sfx } from "./components/Soundtrack";
import { Terminal, type TermLine } from "./components/Terminal";
import { Tui, rowOf } from "./components/Tui";
import { Chip, Window } from "./components/Window";
import { json, receipt, story, testSummary, ui, unfinished, unfinishedStart } from "./data";
import { color, font } from "./theme";
import { vertical as T, within } from "./timeline";

const c = T.cues;
const BUG_AT = c.v1.sentences[1].from;
const S = {
  hook: [0, c.v2.from - 2],
  dont: [c.v2.from - 2, c.v3.from - 4],
  twig: [c.v3.from - 4, c.v4.from - 6],
  work: [c.v4.from - 6, c.v5.from - 8],
  board: [c.v5.from - 8, c.v6.from - 6],
  cta: [c.v6.from - 6, T.total],
} as const;

const SFX: Sfx[] = [
  { at: BUG_AT, name: "notify", volume: 0.3 },
  { at: c.v3.from - 6, name: "whoosh", volume: 0.16 },
  { at: c.v5.from - 6, name: "pop", volume: 0.14 },
  { at: c.v6.from - 6, name: "whoosh", volume: 0.14 },
];

export const Vertical: React.FC = () => (
  <AbsoluteFill>
    <Paper />
    <Scene from={S.hook[0]} to={S.hook[1]} lift={false}>
      <Camera keys={[{ at: 0, scale: 1 }, { at: S.hook[1], scale: 1.04 }]}>
        <Window title="public/style.css — finch" width={1000} height={480} style={{ left: 40, top: 760 }} label={<Chip size={15}>main</Chip>}>
          <Editor lines={unfinished} startLine={unfinishedStart} typeFrom={10} pauseAt={BUG_AT + 4} fontSize={21} cps={24} />
        </Window>
        <div style={{ position: "absolute", left: 40, top: 690 }}>
          <Label at={4}>Your unfinished feature</Label>
        </div>
        <div style={{ position: "absolute", left: 60, top: 330 }}>
          <Notification at={BUG_AT} name={story.teammate} text={story.bug} width={960} fontSize={34} />
        </div>
      </Camera>
    </Scene>
    <Scene from={S.dont[0]} to={S.dont[1]}>
      <div style={{ position: "absolute", left: 90, top: 300 }}>
        <Headline at={c.v2.sentences[0].from - 4} text="Don't stash." size={104} />
        <div style={{ height: 14 }} />
        <Headline at={c.v2.sentences[1].from - 4} text="Don't switch branches." size={104} />
      </div>
      <Window title="Agent chat · finch" width={960} height={430} style={{ left: 60, top: 860 }}>
        <Chat fontSize={32} cps={70} messages={[{ role: "you", text: story.prompt, at: c.v2.sentences[2].from - 4 }]} />
      </Window>
    </Scene>
    <Scene from={S.twig[0]} to={S.twig[1]}>
      <div style={{ position: "absolute", left: 0, right: 0, top: 300, display: "flex", flexDirection: "column", alignItems: "center", gap: 20 }}>
        <Squirrel size={330} />
        <Wordmark size={104} />
      </div>
      <div style={{ position: "absolute", left: 60, top: 920 }}>
        <BranchDiagram
          at={c.v3.from + 4}
          width={960}
          fontSize={30}
          mainLabel="main"
          mainDetail="your folder"
          branches={[{ name: receipt.claude.branch, detail: "its own folder", at: within(c.v3, 0, 0.45) }]}
        />
      </div>
    </Scene>
    <Scene from={S.work[0]} to={S.work[1]}>
      <WorkStack />
    </Scene>
    <Scene from={S.board[0]} to={S.board[1]}>
      <BoardV />
    </Scene>
    <Scene from={S.cta[0]} to={S.cta[1] + 12}>
      <CtaV />
    </Scene>
    <Captions timeline={T} bottom={250} fontSize={46} maxWidth={940} />
    <Soundtrack timeline={T} cut="vertical" sfx={SFX} />
  </AbsoluteFill>
);

const Label: React.FC<{ at: number; children: React.ReactNode }> = ({ at, children }) => {
  const frame = useCurrentFrame();
  const o = progress(frame, at, 12);
  return <div style={{ opacity: o, fontFamily: font.mono, fontSize: 30, color: color.inkSoft }}>{children}</div>;
};

const WorkStack: React.FC = () => {
  const at0 = S.work[0] + 2;
  const cmd = `twiggle work claude ${receipt.claude.branch} --compact`;
  const j = typingEnd(cmd, at0, 80) + 2;
  const testCmd = `twiggle run ${receipt.claude.lease} -- npm test`;
  const t0 = within(c.v4, 0, 0.6);
  const lines: TermLine[] = [
    { cmd: true, text: cmd, at: at0 },
    ...json(receipt.claude).map((text, i) => ({ text, at: j + i })),
    { cmd: true, text: testCmd, at: t0 },
    { text: "⋮", at: typingEnd(testCmd, t0, 80) + 4, tone: "muted" },
    ...testSummary.map((text) => ({
      text,
      at: typingEnd(testCmd, t0, 80) + 8,
      tone: (text.includes("fail") ? "muted" : "ok") as TermLine["tone"],
      mark: text.startsWith("# pass") ? { text, at: typingEnd(testCmd, t0, 80) + 14 } : undefined,
    })),
  ];
  return (
    <AbsoluteFill>
      <div style={{ position: "absolute", left: 40, top: 150 }}>
        <Label at={S.work[0]}>Agent's folder · {receipt.claude.branch}</Label>
      </div>
      <Window title={`agent · ${receipt.claude.branch}`} dark width={1000} height={660} style={{ left: 40, top: 210 }}>
        <Terminal lines={lines} fontSize={23} maxLines={14} padding={26} cps={80} />
      </Window>
      <div style={{ position: "absolute", left: 40, top: 920 }}>
        <Label at={S.work[0] + 4}>Your folder · main</Label>
      </div>
      <Window title="public/style.css — finch" width={1000} height={420} style={{ left: 40, top: 980 }} label={<Chip size={15}>main</Chip>}>
        <Editor
          lines={unfinished}
          startLine={unfinishedStart}
          typeFrom={10}
          pauseAt={BUG_AT + 4}
          resumeAt={c.v4.sentences[1].from - 6}
          fontSize={21}
          cps={24}
        />
      </Window>
    </AbsoluteFill>
  );
};

const BoardV: React.FC = () => {
  const frame = useCurrentFrame();
  const s1 = c.v5.sentences[1];
  const screen = frame >= s1.from - 2 ? ui.mainSelected : frame >= S.board[0] + 20 ? ui.three : frame >= S.board[0] + 12 ? ui.two : ui.one;
  const mainRow = rowOf(ui.mainSelected, "protected");
  return (
    <AbsoluteFill>
      <div style={{ position: "absolute", left: 40, top: 370 }}>
        <Label at={S.board[0]}>twiggle ui · every task on its own branch</Label>
      </div>
      <Camera keys={[{ at: S.board[0], scale: 1 }, { at: s1.from, scale: 1.06, y: -20 }]}>
        <Window title="twiggle ui — finch" dark width={1050} height={520} style={{ left: 15, top: 490 }}>
          <div style={{ padding: "14px 8px" }}>
            <Tui
              screen={screen}
              fontSize={19.5}
              rows={[0, 14]}
              ring={frame >= s1.from ? [{ row: mainRow, opacity: progress(frame, s1.from + 4, 10), tone: color.leaf }] : []}
            />
          </div>
        </Window>
      </Camera>
    </AbsoluteFill>
  );
};

const CtaV: React.FC = () => {
  const frame = useCurrentFrame();
  const [s0, s1] = c.v6.sentences;
  const prompt = story.setupPrompt.join("\n");
  const n = Math.max(0, Math.floor(((frame - (s1.from + 4)) / 30) * 110));
  return (
    <AbsoluteFill style={{ alignItems: "center" }}>
      <div style={{ marginTop: 250, opacity: progress(frame, s0.from - 6, 14), display: "flex", flexDirection: "column", alignItems: "center", gap: 18 }}>
        <Squirrel size={300} />
        <Wordmark size={96} />
        <div style={{ width: 860, textAlign: "center", fontFamily: font.sans, fontSize: 38, lineHeight: 1.35, color: color.inkSoft }}>{story.tagline}</div>
      </div>
      <div style={{ marginTop: 50, opacity: progress(frame, s1.from - 4, 12) }}>
        <Window title="Agent chat · your project" width={960} height={300} style={{ position: "relative" }}>
          <div style={{ padding: 28, fontFamily: font.mono, fontSize: 24, lineHeight: 1.6, color: color.ink, whiteSpace: "pre-wrap" }}>{prompt.slice(0, n)}</div>
        </Window>
        <div style={{ marginTop: 28, textAlign: "center", fontFamily: font.mono, fontSize: 32, color: color.ink }}>{story.repoUrl}</div>
      </div>
    </AbsoluteFill>
  );
};
