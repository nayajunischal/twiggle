import rec from "./recordings.json";

// Everything Twiggle "says" in the video comes from recordings.json, which
// scripts/import-recordings.mjs builds from a real run of recording/record.sh.

export type TuiSpan = { text: string; bold: boolean; reverse: boolean; fg: string; bg: string };
export type TuiScreen = { columns: number; rows: TuiSpan[][] };

export const ui = {
  welcome: rec["ui-welcome"] as TuiScreen,
  empty: rec["ui-0"] as TuiScreen,
  one: rec["ui-1"] as TuiScreen,
  two: rec["ui-2"] as TuiScreen,
  three: rec["ui-worktrees"] as TuiScreen,
  mainSelected: rec["ui-main"] as TuiScreen,
  released: rec["ui-released"] as TuiScreen,
  reused: rec["ui-reused"] as TuiScreen,
};

const home = "/home/sam";
export const tilde = (path: string) => (path.startsWith(home) ? "~" + path.slice(home.length) : path);

export const receipt = {
  claude: rec["work-claude"],
  codex: rec["work-codex"],
  opencode: rec["work-opencode"],
  next: rec["work-next"],
};

/** Pretty JSON exactly as the CLI printed it. */
export const json = (value: unknown) => JSON.stringify(value, null, 2).split("\n");

export const deps = { first: rec["deps-claude"], next: rec["deps-next"] };

/** `git diff -U0` in the agent's folder after the fix, verbatim. */
export const fixDiff = (rec["fix-u0"] as string).trimEnd().split("\n");

/** The unfinished feature on main: the diff's context and added lines. */
export const unfinished = (rec["main-unfinished"] as string)
  .split("\n")
  .filter((l) => l && !/^(diff --git|index |--- |\+\+\+ |@@)/.test(l));

const hunkStart = (diff: string) => Number(/@@ -\d+(?:,\d+)? \+(\d+)/.exec(diff)?.[1] ?? 1);
export const unfinishedStart = hunkStart(rec["main-unfinished"] as string);
export const fixStart = hunkStart(rec["fix"] as string);

export const mainStatus =(rec["main-status-after"] as string).trimEnd();

/** The test summary lines from `twiggle run … -- npm test`. */
export const testSummary = (rec["test-claude"] as string)
  .split("\n")
  .filter((l) => /^# (tests|pass|fail) /.test(l));

export const testNames = (rec["test-claude"] as string)
  .split("\n")
  .filter((l) => /^ok \d+ - /.test(l));

export const fixCommit = (rec["fix-commit"] as string).trim(); // "<hash> <subject>"
export const fixHash = fixCommit.split(" ")[0];
export const fixSubject = fixCommit.slice(fixHash.length + 1);

export const leaseShort = (lease: string) => (lease.length > 18 ? lease.slice(0, 18) + "…" : lease);

// Fictional demo content around the real run.
export const story = {
  bug: "Iced orders are showing a hot cup on the order rail.",
  teammate: "Priya",
  prompt: "Iced orders show a hot cup on the order rail. Fix it and run the tests.",
  tasks: [
    { client: "Claude Code", prompt: "Fix the hot cup on iced orders.", receipt: rec["work-claude"] },
    { client: "Codex", prompt: "Add an order history filter.", receipt: rec["work-codex"] },
    { client: "OpenCode", prompt: "Update the setup docs.", receipt: rec["work-opencode"] },
  ],
  repoUrl: "github.com/nayajunischal/twiggle",
  tagline: "Give each coding task its own branch and folder. Keep working in yours.",
  setupPrompt: [
    "Set up Twiggle for this project. Check whether it's already installed.",
    "If needed, install it outside this project using the README at",
    "https://github.com/nayajunischal/twiggle",
  ],
};
