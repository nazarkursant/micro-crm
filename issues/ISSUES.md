# Issues — from plan.md (2026-12-08)

Issue numbers match `plan.md`, so you can say **"work on issue N"**.
Status: `todo` · `blocked` (waiting on your answer) · `doing` · `done`. Every session appends to [LOG.md](LOG.md).

**Rule for the agent that picks up an issue:** read this file's entry for it, then the `LOG.md` lines for it, and check that its `Needs` are `done` and its `Questions` are answered. If they aren't, ask before you build. When the work is finished, set the status here and add one line to the log.

---

## Before anything: phase 0 (housekeeping, ~15 min)

| # | What | Why |
| --- | --- | --- |
| 0a | ✅ **Commit the current work.** Git has only one commit. About 4,400 changed lines are uncommitted, and review.py, site_export.py, site_preview.py and 5 test files are untracked. | Every issue below rewrites the schema or catalog.py. Without a commit there's no way back. |
| 0b | ✅ Fix CLAUDE.md: it says schema `user_version = 7`, but the code is at 9. It also doesn't mention attributes, Review, site preview or the build-site-page button. | Agents read CLAUDE.md first, and right now it's wrong. |
| 0c | ✅ (`../backups/local-2026-12-08.zip`) Make a **backup** of `local/` (a dated zip or Time Machine check). | Money data (#1, #2) can't be rebuilt from the files. |

---

## Execution order

The order follows from dependencies and saves the most tokens: schema changes are grouped into as few migrations as possible, and each part of the code is opened once per phase.

| Phase | Issues | Theme |
| --- | --- | --- |
| 1. Decide | **13**, 19, 11 (decision only), 28 | Design rules, CRM scope and the folder layout. Everything after this depends on them. |
| 2. Identity quick wins | 3, 4, 21, 35 | Small edits to collections and listings. Planned as **one migration (v10)**. |
| 3. Money | 2 → 1 → 12 → 7 | Supply, expenses/sales, extras that use up supply, analytics. Planned as **one migration (v11)**. Orion (astra) checks the plan first. |
| 4. Files & agents | 11 → 17 → 5 → 9 → 14 → 16 → 26 | Folder layout, one output format for /forma and /stl, JSON intake, preview standard. |
| 5. Review UX | 32 → 33 | Review previews, trash, side-by-side reference, idea board. |
| 6. Agent protocol | 10 → 18 → 6 → 8 → 36 → 20 | Docs collection, internal to-do list, Etsy agent, page-build log, bundles. |
| 7. Undo | 34 | Undo for recent actions. Last, because it touches every write. |
| 8. Website (`../propagenza`) | 15, 27, 29, 30, 23, 31, 22, 24, 25 | Can run in a **separate session at the same time**, since it's a different repo. |

---

## Phase 1: Decide

### 13. Visible difference between Physical / Digital (and Supply), plus a design review — `todo`
- Type: design · App
- Plan: you send screenshots of what looks bad → Noor (ui-designer) proposes fixes → the agreed rules go into `docs/sunny-card-theatre.md` → build.
- **Yes, start here.** Every new page (Expenses, Supply, Docs, Bundles) then gets built with the new rules once, not restyled later.
- **Your feedback (2026-12-08):**
  - Photos open in a new browser tab → open them **inside the app** (a viewer that steps through them).
  - The **To-do** panel is clumsy → make it even (same row height, buttons lined up), and keep **done items visible** (checked, greyed) instead of hidden under "Completed (1)".
  - The **Photo** section looks weird → redesign it.
  - **SKU, price and notes** belong on the item's **Overview**.
- Still open: should Physical vs Digital differ by colour, an icon, a badge, or all three? (Noor will propose.)

### 19. What CRMs like this usually have — `todo`
- Type: research (answer in chat, ~no code)
- Output: a short list of what's missing, with keep/skip for each. A first pass is in "What you missed" below.

### 28. "Am I cooked?" — `done`
- No 🙂 There are 36 items, but about 10 are one-session jobs, the website ones run in parallel, and the order below means nothing gets built twice.

---

## Phase 2: Identity quick wins

### 3. Rename items (allow editing) — `todo`
- Type: App · small
- Now: the **Title** can't be typed. It's read from the Etsy link's words (decisions.md). The design **name** (`Modern 4`) is built from the collection name and becomes the STL filename.
- **Decided:** the title can be typed. The Etsy link fills it **only when it's empty**; a title you typed or renamed is never overwritten.

### 4. Custom SKU code for a collection that stays when the collection is renamed — `todo`
- Type: App · small
- Now: a sub-collection's code (`3M`) is fixed after its first item. But renaming a collection that has items is **refused**, because design names and STL filenames use the name.
- Plan: let you type the code (unique, letters and digits). Allow renaming a collection with items, keep the SKU, and decide what happens to design names and files.
- **Decided:** renaming a collection **renames its design names and files** (crash-safe journal, like a move). It **never changes SKUs**. If you change a SKU by hand, the money records (#1) follow it: they point to the listing, not to the SKU text, so old sales show the new SKU.

### 21. Link as a new attribute type for collections — `todo`
- Type: App · small. Collection attributes already exist (`text`, `file`, `image`). Add `link` (a clickable URL, checked for http/https).

### 35. Simplify the activity log — `blocked`
- Type: App · small
- Keep only: item added · Etsy link live · web page created · web page added to the site. Suggested additions: **sold** (from #1), **moved/renamed**, **deleted**.
- Question: hide the other events, or stop writing them? Recommendation: stop writing them; keep the old rows but show only the kept types.

---

## Phase 3: Money (one migration; Orion checks the plan first)

### 2. Supply collection — `todo` (needs 13)
- Type: App · medium · new page
- Supply items (bamboo stalks, filament, glass tubes 4"/6"/8", sand, concrete, …): name, unit (pcs, lb, oz, g, kg, ml, ft…), link(s), current stock, **price per unit calculated** from purchases.
- "Add supply" dialog: pick or create the type → unit → amount → total price → it shows the price per unit.
- Questions: should price per unit be the **last** purchase or an **average** of all purchases? (recommended: weighted average). Should adding a supply purchase **also create an expense** automatically (recommended: yes, one entry, no double typing)?

### 1. Expenses / profit page — `blocked` (send the spreadsheet when we start)
- Type: App · large · new page + import
- Expenses: category (3D printer, glass, concrete, mold, tools, misc), price, date, tracking number (optional), notes.
- Sales: "Add sale" on the page plus a **Sale** button on every item (SKU prefilled). Search by name or SKU, or "custom sale". Amount, source (Etsy, FB, hand, IG, TikTok, other), price suggested from the SKU and editable, commission (Etsy rate / FB 10% / custom / none). **Gift**: counts as an expense at cost.
- Top of page: spent / made / profit (green if made > spent, otherwise red).
- Import: your xlsx from Google Drive (Drive connector is available).
- Research: Etsy API (Open API v3; OAuth app approval needed; can read receipts/transactions → automatic sales import later). Results go to LOG.
- Questions:
  1. **Agent: ask the owner to send the spreadsheet when you start this issue.** Import once, or keep syncing? (see the note on Google Drive under #22)
  2. "Etsy rate" means what exactly? Etsy takes 6.5% transaction + ~3% + $0.25 payment processing + $0.20 listing, and sometimes Offsite Ads 12–15%. One "Etsy ≈ X%" number, or the real formula?
  3. A **gift's cost**: where does it come from? There's no cost per item yet. Options: type it on the item; or calculate it from #12 extras + supply prices (+ filament grams).
  4. Should a physical sale **reduce the listing's stock** too?
  5. Add categories: **packaging, shipping/labels, fees & ads, supplies (from #2)**?

### 12. Extras inside an item (glass tube, bamboo stalk) — `todo` (needs 2)
- Type: App · medium
- Plan: a **bill of materials** per physical listing (and per variant): list of `supply item × quantity`. E.g. "Concrete Propagation Station with Glass" = 1× glass tube 6" + 1× bamboo 8". A sale subtracts these from supply stock. The same list gives the **item cost** (answers #1 Q3).
- **Decided:** per **variant** (the buyer's choice picks the tube/bamboo), falling back to the listing's list.

### 7. Analytics (bottom of the Expenses page) — `todo` (needs 1)
- Type: App · small
- Monthly revenue, monthly sales count, and profit for the last 12 months as bars + a line. Also by source (Etsy/FB/…) and the top 5 SKUs.

---

## Phase 4: Files & agents

### 11. Clean folder structure — `todo`
- Type: App · large (migration of real files)
- Now: `projects/models/<slug>-<id>/Collection N.stl` + `projects/<physical|digital>/<slug>-<listing>/photos/{raw,ready}`. The model and the photos live in different trees.
- Proposed:
  ```
  library/
    <Collection>/<Sub-collection>/<SKU base e.g. 3M-004>/
      stl/            main.stl + parts/ (multi-part)
      item.json       (the description agents read/write, see #5)
      photos/raw/  photos/clean/   (physical)
      digital/photos/              (digital renders)
      notes.txt
      zip/            (buyer ZIP for /stl for etsy)
  ```
- Missing from your tree: **mold files (#26)**, **attribute files**, **review originals** (`review-source`), and where **physical vs digital** photos go (one item folder holds both).
- **Decided:** one folder per **design** as above; **digital images get their own folder** (`digital/photos/`). Folder name: `3M-004 Modern 4` (recommendation, not yet confirmed). Risky: it moves every real file → backup first (0c); Orion reviews it.

### 17. One output format for /forma and /stl for etsy — `todo`
- Type: research + agent skills
- Compare `~/Documents/forma` (SKILL.md/AGENTS.md) and `~/Documents/Stl for etsy` (AGENTS.md, STL-listings-agent-brief.md, skills/). Write **one submission spec** (folder layout + `submission.json`) that both write to `local/review/`. Output: a prompt you send each agent once, to update its skill.

### 5. Designer JSON (every file described) — `todo` (needs 17)
- Type: spec + App
- `docs/agents/submission-json.md`: which fields designers fill (name, collection, kind P/D/both, dimensions, files[] with role per file, print settings, intended price, preview list…).
- On Review import: read the JSON, fill the item, **list what's missing and ask you**.

### 9. Preview standard — `todo` (needs 17)
- Type: spec. The rules for camera, framing, background and "fully visible object" (propagation 1 is cropped) go into the same spec for both agents. Question: is there a good example image to use as the reference?

### 14. Auto-suggest files when uploading an STL — `todo` (needs 5, 11)
- Type: App · medium. On STL upload, scan the same folder for png/jpg/md/txt/json/zip that match the name, SKU or JSON listing. Show the obvious matches **already ticked** and the rest unticked.

### 16. Every digital item needs one real-life image — `todo`
- Type: App · tiny. A derived to-do: "Add a real photo" while a digital listing (and its physical counterpart) has no `ready` photo marked *real*. Needs a "real / render" flag on photos.

### 26. Mold images — `blocked`
- Type: App · small. Question: should mold photos and STLs live on the item (a "Mold" attribute in the collection, which already works today), or in a separate Molds list shared by many items (decisions.md: "a mold used by several designs")?

---

## Phase 5: Review UX

### 32. Review previews, staging and trash — `todo` (needs 17)
- Type: App · medium
- Image grid preview of each submission; select some → "next stage"; the next submission from /forma automatically clears the ones that moved on; **Delete submission → trash bucket** (restore or empty); a reference image shown side by side if the submission has one.

### 33. Idea board under Design review — `todo` (needs 32)
- Type: App · medium
- Drop images onto a board; select some + choose one of 2 saved prompt templates; the prompt text is editable and saved; Copy turns `[image]` into absolute file paths.

---

## Phase 6: Agent protocol

### 10. Docs collection (owner documents, not app docs) — `todo`
- Type: App + content
- Stored in `local/docs/` (git-ignored, yours). Same feel as Supply: add, list, open. Seed it from /stl for etsy and /forma (Etsy rules, glass info, printer notes), brand identity from the "me" repo, photo guidelines.
- "me" repo is on **GitHub**. Agent: find it with `gh repo list` (or ask the owner for its name) and copy only the brand-identity docs.

### 18. Internal to-do list and agent protocol — `todo` (needs 10)
- Type: App + protocol
- One **To-do** page that collects the derived to-dos of every item. Order: oldest first, **"almost ready" first** (everything done except the web page or the Etsy listing). Agents close a to-do by doing the thing (e.g. saving the Etsy draft link closes "Etsy draft"). New to-dos: **Etsy draft**, **digital preview images**.
- `docs/agents/PROTOCOL.md`: how an agent finds work, reads an item, writes back (HTTP with the `X-Propagenza-Request` header, or the MCP planned in decisions.md).

### 6. Etsy listing agent that only reads the CRM — `todo` (needs 5, 18)
- Type: agent prompt. The existing Etsy prompt is extended: facts come only from the CRM (sizes, price, images, files); the agent writes only the description.

### 8. "Create web page" leaves a log; the prompt says to process it — `todo`
- Type: App · small. Every build-site-page press appends to `local/site-queue.md`. One prompt: "read the queue, add those pages, delete each line when done".

### 36. Create pages for a whole sub-collection — `todo` (needs 8)
- Type: App · small. A button on a sub-collection that queues every item that's ready.

### 20. Bundles for digital products — `todo` (needs 18)
- Type: App · large. A separate Bundles list: pick digital items → a script builds the license + ZIP; bundle fields: link, price, images, SKU; two prompts (preview images agent, Etsy listing agent).
- Question: is the license text the same for every bundle? Is there an existing license file?

---

## Phase 7

### 34. Cmd+Z (undo) — `todo`
- Type: App · large if it covers everything. Recommendation: undo the **last 20 edits to fields** (price, title, notes, links) and **restore deleted** items from Trash. Not file moves. Question: is that enough?

---

## Phase 8: Website (`../propagenza`, a separate session)

| # | Issue | Type | Note |
| --- | --- | --- | --- |
| 15 | Fix website image gallery + other issues | fix | Question: which issues? List them or send screenshots. |
| 27 | One image ratio for the website | site | Decide the ratio (4:5 suggested for products) → crop rule in the exporter. |
| 29 | Visual difference between digital and physical on the site | site design | Read DESIGN.md → change → write it back into DESIGN.md. Do it together with #13. |
| 30 | More pictures for digital (and physical); change the image generator | site + agent | Ties to #9 and #16. |
| 23 | SEO: Google Search Console, what people search for, a stem/vase calculator | site + research | The calculator: vase height → stem length, vase size → number of stems. Interactive page. |
| 31 | Google Analytics tag | site · tiny | GA4 needs your measurement ID. Netlify site → add to the page templates. |
| 22 | Daily site-visit stats in the CRM | App + API | **GA4 Data API** / Search Console API, once a day (service-account key). **Google Drive note (owner asked about connecting the spreadsheet to Drive):** the CRM stays the source of truth (offline). Option A: Claude imports/exports the sheet through the Google Sheets connector when asked (no setup). Option B: the app pushes expenses/sales to one Google Sheet daily with the same service account as GA4. Recommendation: A now, B together with #22. |
| 24 | Vase rental for events (Kirkland, Eastside, Seattle) | site content | A page + contact form. |
| 25 | Corsages / boutonnieres (Kirkland) | site content | A "request" page to measure demand; requests are counted. |

---

## What you missed (19, first pass)

1. **Dates** on every expense and sale. Analytics (#7) needs them.
2. **Cost per item (COGS).** Needed for gifts, for real profit per sale and for pricing. Comes from #12 + supply prices.
3. **Shipping and packaging** as costs; **refunds/returns** as negative sales.
4. **Receipts:** attach a photo or PDF to an expense (for taxes).
5. **Sales tax:** Etsy collects it in WA. Hand/FB/IG sales in WA may need it collected and reported. Mark "tax collected" on a sale.
6. **Customers and orders:** rentals (#24), corsages (#25) and custom molds need a customer, a date and a status (requested → confirmed → done). This is the core of a usual CRM.
7. **Low-stock alerts** for supply (e.g. fewer than 5 glass tubes 6").
8. **Backups** (0c) and an **export to xlsx** of expenses and sales for your accountant.
