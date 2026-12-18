# chess-mvp — Move Classification Badge Design System

This document defines the three original SVG badge design families created for `chess-mvp`: **A — Minimal**, **B — Premium**, and **C — Competitive**.

> **Status:** Candidate designs for review and selection. No active application files have been modified and no existing badges have been replaced or deleted.

---

## 1. Existing System Inventory (Baseline)

All **10** move classification categories present in `chess-mvp` (`index.html` `classificationOrder` / `badgeIcons` and `assets/move-icons/`):

| # | Category | Existing Asset | Existing PNG Size | Symbol Motif |
|---:|---|---|---|---|
| 1 | Brilliant | `brilliant.png` | 129 × 126 px | Çift parıltı (Double sparkle) |
| 2 | Great | `great.png` | 130 × 126 px | Yukarı yönlü çift şerit (Double upward chevron) |
| 3 | Best | `best.png` | 130 × 126 px | Dört köşeli yıldız (Four-pointed star) |
| 4 | Excellent | `excellent.png` | 131 × 130 px | Çift onay işareti (Double checkmark) |
| 5 | Good | `good.png` | 128 × 125 px | Tek onay işareti (Single checkmark) |
| 6 | Book | `book.png` | 128 × 126 px | Açık kitap (Open book) |
| 7 | Inaccuracy | `inaccuracy.png` | 129 × 126 px | `?!` (custom vector paths) |
| 8 | Mistake | `mistake.png` | 130 × 125 px | `?` (custom vector paths) |
| 9 | Blunder | `blunder.png` | 130 × 126 px | `??` (custom vector paths) |
| 10 | Miss | `miss.png` | 132 × 132 px | Kırık hedef (Broken target) |

### Rendered Pixel Sizes in `chess-mvp`

| UI Context | CSS / SVG Rule | Rendered Size |
|---|---|---:|
| Variation line | `.variation-line .classification-icon` | **14 × 14 px** |
| Mobile board overlay (430×900) | `#badge-elements image` (`0.3825` sq × `38.65 px`) | **14.78 × 14.78 px** |
| Move list cell | `.move-cell .classification-icon` | **16 × 16 px** |
| Tools / Legend panel | `#tools-panel .classification-icon` | **16 × 16 px** |
| Current / Best move summary | `.summary-icon` | **18 × 18 px** |
| Desktop board overlay (1280×800) | `#badge-elements image` (`0.3825` sq × `81.5 px`) | **31.17 × 31.17 px** |

---

## 2. Shared Geometry & Mathematical Centering Standard

Every SVG in all three families adheres to the following strict geometric contract:

- **Coordinate Space:** `viewBox="0 0 64 64"`, `width="64"`, `height="64"`
- **Outer Circle Center:** `(32, 32)` (exact)
- **Outer Circle Radius:** `r = 30.0` (2-unit edge buffer prevents sub-pixel clipping at 14–64 px)
- **Safe Inner Radius:** `r = 28.0` (Minimal / Premium), `r = 25.2` (Competitive inner obsidian core)
- **Analytic Bounding Box:** Computed by dense curve sampling (`80–100` segments per Bezier/arc) plus full stroke radius (`stroke-width / 2`, with `1.15×` conservative factor on miter joins).
- **Geometric Centering Formula:**
  ```text
  symbolCenterX = (minX + maxX) / 2
  symbolCenterY = (minY + maxY) / 2
  translateX = 32 - symbolCenterX
  translateY = 32 - symbolCenterY
  ```
- **Optical Centering:** Small, controlled adjustments (`|dx| ≤ 0.5`, `|dy| ≤ 0.4` units) applied only to visually asymmetric glyphs (`Brilliant`, `Great`, `Excellent`, `Good`, `Book`, `Inaccuracy`, `Mistake`, `Blunder`). Symmetric glyphs (`Best`, `Miss`, and `Competitive/Book`) use `(0.0, 0.0)`.
- **No External Fonts / No Rasters:** `?`, `!`, `?!`, and `??` are constructed purely from cubic Bezier, polyline, polygon, and circle primitives.

---

## 3. Color System & Contrast

| Category | Base Fill | Light Stop (Premium) | Dark Stop (Premium) | Competitive Ring | Competitive Symbol | Minimal/Premium Symbol |
|---|---|---|---|---|---|---|
| Brilliant | `#0896A3` | `#1CB6C4` | `#056F7A` | `#18C5D4` | `#3FE3F2` | `#FFFFFF` |
| Great | `#3674D1` | `#5592EB` | `#2353A3` | `#4C92F7` | `#6CB0FF` | `#FFFFFF` |
| Best | `#418A44` | `#58AD5B` | `#2C662F` | `#52B856` | `#6EE072` | `#FFFFFF` |
| Excellent | `#5C9C43` | `#76BA5B` | `#42752E` | `#73C253` | `#8EE66B` | `#FFFFFF` |
| Good | `#7AA144` | `#94BD5B` | `#5B7B2E` | `#95C452` | `#B0E368` | `#FFFFFF` |
| Book | `#9E8258` | `#B89C70` | `#78603C` | `#C2A374` | `#E0C294` | `#FFFFFF` |
| Inaccuracy | `#E5B83B` | `#F2CC5E` | `#C2931B` | `#F0C343` | `#FFD354` | `#211A06` |
| Mistake | `#DF7C26` | `#F09848` | `#B55D12` | `#F28D35` | `#FFA552` | `#FFFFFF` |
| Blunder | `#D94848` | `#ED6666` | `#AD2D2D` | `#F05454` | `#FF6E6E` | `#FFFFFF` |
| Miss | `#8F5EB5` | `#AA78D1` | `#6B3E8F` | `#A870D4` | `#C792F5` | `#FFFFFF` |

> **Contrast Note:** `Inaccuracy` uses warm obsidian (`#211A06`) on golden yellow (`#E5B83B`) in Minimal and Premium (~9.6:1 contrast ratio) so the badge remains unmistakably yellow while staying crisp at 14–16 px. `Good` and `Excellent` greens were calibrated so all Minimal/Premium badges meet WCAG ≥ 3:1 non-text graphical contrast.

---

## 4. Design Family Profiles

### A — Minimal
- **Visual language:** Flat solid circular fill (`r = 30`), zero gradients, zero shadows, zero borders. Clean rounded-cap geometric glyphs (`stroke-linecap="round"`, `stroke-linejoin="round"`).
- **Character:** Modern, timeless, noise-free, maximum clarity at 14–16 px.

### B — Premium
- **Visual language:** Subtle 3-stop diagonal linear gradient medallion (`r = 30`), delicate inner highlight/shadow rim (`r = 28.75`, `stroke-width="1.5"`), faint upper specular sheen (`opacity="0.12"`), and subtle `1.1`-unit vertical depth shadow (`opacity="0.18"`) under white glyphs.
- **Character:** Polished, tactile chess-platform aesthetic that retains full small-size clarity without heavy glows.

### C — Competitive
- **Visual language:** Bold category-colored outer ring (`r = 30`) framing a high-contrast dark obsidian core (`#151A22`, `r = 25.2`) with a subtle inner track (`r = 23.9`), paired with sharp, angular, faceted geometric symbols (`butt` caps, `miter` joins, straight-edged stars, square dots, tapered `!`).
- **Character:** Sporty, high-contrast esports identity that pops equally strongly on light wood squares, dark wood squares, and dark/light UI panels.
