# Storyboard: main cut

Every scene boundary is computed from the narration (`src/Main.tsx`, `S`).
"Real" means drawn from the recorded run in `src/recordings.json`.

| # | Time | Narration | Picture | Source | Sound |
| --- | --- | --- | --- | --- | --- |
| 1 | 0:00–4.1 | You're halfway through a feature. Then a bug comes in. | Light editor, `public/style.css` on `main`. Sam types the rush-badge rule. Priya's bug report drops in at "bug"; typing freezes. Slow push-in. | Real uncommitted diff | Sparse low pluck; notification chime |
| 2 | 4.1–11.4 | Now what? Stash…? Switch…? Clone… reinstall…? | "Now what?" Three dark terminal cards pile up, one per question: `git stash`, `git switch -c`, `git clone` then `npm install` with a crawling bar. Slight shake as it stalls. | Generic Git and npm output, not Twiggle | Music stays sparse |
| 3 | 11.4–17.3 | Or just ask your agent. With Twiggle, every task gets its own branch and its own folder. | Whoosh; the pile clears. Agent chat: the bug typed and sent with a click. Chat slides left; squirrel and wordmark appear; a twig grows from `main` to `task/iced-cup` with its real folder path. | Real branch and path | Whoosh, click; arrangement opens up |
| 4 | 17.3–26.4 | Your agent reserves a workspace, fixes the bug there, and runs the tests. Meanwhile, you keep typing. Your unfinished work never moves. | Agent terminal, centered: `twiggle work claude task/iced-cup --compact` and its receipt (branch marked), `git diff -U0` (one line changed), `twiggle run … -- npm test` with `# pass 3` marked. On "Meanwhile" the terminal slides right and Sam's editor slides in, finishing the second line. `git status --short` shows ` M public/style.css`. | All real | Pop on receipt, soft success on tests |
| 5 | 26.4–31.8 | Need more help? Send three tasks at once. Each one gets its own space. | Three chat panels: Claude Code, Codex, OpenCode. Each prompt types, then "Reserved a workspace:" with its real branch and folder. | Real receipts | |
| 6 | 31.8–36.2 | Here's every task, on its own branch. Yours stays protected. | The real `twiggle ui` dashboard steps 0 → 1 → 2 → 3 tasks, camera pushes in; on "protected" the selection moves to `main` and a leaf-green ring settles on it. | Real dashboard captures | Whoosh |
| 7 | 36.2–39.7 | The fix is saved, ready for your review. | Browser with Finch's main preview (hot cups on iced drinks). A wipe reveals the agent folder's preview: iced cups. Chip: `task/iced-cup · <hash> Show the iced cup on iced tickets`. Zoom onto Theo's iced latte. Held 1.3 s. | Real Playwright screenshots and commit | Pop |
| 8 | 39.7–42.7 | No stashing. No juggling branches. | Two large lines of type on paper. | | |
| 9 | 42.7–46.6 | And the next task can reuse the setup that's already done. | Terminal: `twiggle work claude task/rush-badge --compact` with `"action": "reused"` marked, then `twiggle deps …` with `"reused"` marked. | Real | |
| 10 | 46.6–55.1 | Twiggle. Paste one prompt into Claude Code, Codex or OpenCode. Your agent sets it up. | Squirrel, wordmark, README tagline. Card with the README setup prompt typing. "Your agent sets it up" and the repo URL. Held 2.4 s, music fades. | README text | Whoosh; music fade |

Captions sit at the bottom center throughout, one sentence at a time.

## Vertical, teaser and loop

- **Vertical (25 s):** the same beats stacked for a phone: bug report over
  editor → "Don't stash / Don't switch branches" and the chat → squirrel and
  twig → agent terminal above Sam's editor → real dashboard with `main`
  ringed → end card with the setup prompt and URL.
- **Teaser (15 s, square):** bug report → chat and twig → tests pass while
  the editor keeps typing → end card held for 4 s.
- **Homepage loop (14 s, silent):** three chat cards arrive one by one while
  the real dashboard steps through 0, 1, 2 and 3 reserved tasks, then the
  first task's release (`pool · available`). Everything fades back to the
  empty dashboard, which is also the first frame, so it loops seamlessly.
