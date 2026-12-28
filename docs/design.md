# Design

- **Audience:** a law firm's litigation team, on a shared screen.
- **Feel:** a quiet, expensive law firm. Space, serif type, few colors, the brief as the star.
- **Must avoid:** the generic AI product look, old legal software, legal clip art, anything playful.
- **The moment:** verdicts land on the brief. Press Check, the page scrolls down the brief by itself, and each citation gets marked as the team finishes it.

## Rules every direction follows
- Near-white paper, warm or tinted black ink, one regular-weight book serif for headlines and the brief, a plain sans for everything else, solid ink buttons with 3-4px corners, hairlines, color-only hovers.
- Color means a verdict and nothing else: red is a problem, green holds up, amber needs a person. A word always goes with it.
- A verdict shows only after the team has really finished that citation. If someone scrolls, the page stops scrolling by itself. With reduced motion on, it doesn't scroll by itself.
- Banned: gradients, glows, sparkle or robot icons, chat bubbles, gavels, scales, columns, leather, pills, bouncy motion.

## The design: Corner office
Team on the left, brief in the middle, decisions on the right.

| Token | Value | Used for |
|---|---|---|
| night / lift | #141A18 / #2B3633 | Team panel / an agent at work |
| wall | #2F3B38 with fine grain | Behind the brief |
| paper / tint / line | #FDFCF9 / #F4F2EC / #DEDCD5 | Brief and decisions / hover / hairlines |
| ink / soft | #151816 / #5B635E | Text and main button / secondary text |
| on / dim | #E9ECE8 / #9AA7A1 | Text on the dark panel |
| red | #9A3226 on #F6DFDA | Wrong case, Doesn't say that, Sent back. The citation is struck through |
| green | #2C6148 on #DCEBE2 | Holds up, Confirmed, Kept by the partner, Found by hand |
| amber | #7A540A on #F5E8C9 | Can't verify, Partner's call |

- **Type:** Libre Caslon Text, regular weight only, for the brief, headlines, managers and case names. Instrument Sans for everything else. Nothing below 14px on a desktop. With no internet it uses Baskerville and Helvetica Neue, checked.
- **Sizes:** brief 17/33, headline 24/32, case names 17/24, body 15/21.
- **Layout:** 272px, flexible, 460px. Narrower columns under 1200px. 1 column under 900px, with 44px buttons.
- **Motion:** the brief waits at each citation until the team has finished it, then the verdict colors in over 0.35s and its row slides into the list. About 18 seconds on a saved run. Scrolling, or clicking a citation, tab or role, stops the scrolling.

## Rejected directions
- **A. Reading room** (Newsreader, warm white, verdicts as margin notes): the quietest, but the agent team shrank to 1 line of names.
- **C. The docket** (Spectral, white and deep green, a table of cases by agent): clear on who agreed, but the brief got less room and it looked like a spreadsheet.
