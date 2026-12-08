# Owner decisions — interview 2026-12-05

These answers replace the matching proposals and open questions in `README.md`.

## Decided

| Topic | Decision |
| --- | --- |
| Users | One person on one Mac. No sync, no multi-user, no moving to an external drive. |
| Model revisions | **No revision history.** A new STL replaces the old one on the same design; the old file is moved to the macOS Trash (recoverable there, gone from the Library). The design keeps its name and number. Log the replacement in the item's activity. |
| Print file | "Open in slicer" opens the item's one current STL. No tested or untested tracking and no G-code confirmation. |
| Printing | Bambu Studio is enough. **No "Send to printer"** button, no printer integration. |
| Variants | Options on one listing, such as color or size. Each option has its own price and stock. |
| Physical cover | The first finished (`ready`) photo becomes the cover automatically. The owner can change it later. |
| Preview rule | Digital listing shows the STL render. Physical listing shows its cover photo, or the STL render if it has none. (Already built.) |
| In-app viewing | STL 3D preview and photos only. G-code and 3MF open in other apps. |
| Molds | Store mold STL files and casting notes, linked to the design. Storage location isn't needed. |
| Calculators | Both of them: **mold material** (mold box volume minus master volume) and **concrete per cast** (cavity volume × casts + waste %). Volumes are read from the STL files using the owner's `forma` engine (`~/Documents/forma`, `forma inspect`, or its MCP). Results are in **grams**. STLs are in millimetres. |
| Stores | Etsy, plus the owner's own site, which links to Etsy. Save the Etsy URL and the site page URL per listing. |
| Etsy listing task | Keep it simple. A **Prompt** button makes a ready-to-copy prompt (mainly for ChatGPT/Codex): which files to grab (ready photos, STL), which skill to use, "upload and make a draft listing", "return the Etsy link". Saving the Etsy link closes the task. |
| Website | A local copy of the site exists, so changes are checked locally before git push or deploy. Every item has an **Update site** button. It makes a prompt with the item's site page link and the latest changes since the last confirmed update, such as new images and changed links or price. |
| AI access (MCP) | Look up and navigate: find an item, list its to-dos, return linked photo and file paths. Read-only at first. |

## Listing identity and clean-up (decided 2026-12-05)

- **Title** comes only from the Etsy link's words, read offline from the link (no fetching Etsy). There is no Website title field. A hand-typed title from before was moved into the aliases.
- **Two levels of collections** (decided 2026-12-05): a top-level collection holds sub-collections; items go only in sub-collections.
- **SKU** is generated (format decided 2026-12-05): first letter of the top-level collection + first letter of the sub-collection + design number + P/D, e.g. `3M-001-P` (3d Printed / Modern), `CR-004-P` (Concrete / Root). Two sub-collections with the same letters get `CM`, `CM2`. The code is fixed once the sub-collection has its first item. Existing generated SKUs were converted; the old SKU is kept as an alias. The owner can change a listing's SKU by hand (decided 2026-12-05); the old one is kept as an alias. Moving a design still gives it new generated SKUs.
- **Raw photos** are for physical listings only.
- **Photos to-do.** "Add photos" is a to-do. Clicking any open to-do goes where it is done (e.g. it opens the photo upload).
- **Delete tools.** Photos, one listing, a whole design, empty collections. Files go to the macOS Trash.
- **Collections can be reworked.** Change the parent, delete empty ones, rename only while empty.

## Moving designs and collection colours (decided 2026-12-05)

- A design can move to another collection. It gets that collection's next number and a **new SKU** (e.g. `CON-002-P` → `ROO-001-P`); the STL is renamed. The UI warns first, and the old SKU stays as an alias. Update the SKU on Etsy and the site by hand.
- Collections take a colour from preset swatches (or none). A sub-collection without its own colour uses its parent's; its own colour overrides.

## Concrete mix (decided)

- Dry mix is **1 part sand : 1 part concrete** by weight.
- Water is **20 g per 100 g of dry mix** (20% of dry weight).
- Calculation per cast: cavity volume (cm³, from `forma`) × wet-mix density = wet grams. Dry = wet ÷ 1.2. Sand = concrete = dry ÷ 2. Water = dry × 0.2. Then × number of casts × (1 + waste %).
- Wet-mix density is a setting. It defaults to **2.2 g/cm³** (typical sand-cement mortar), which is an assumption. Calibrate it by weighing one fresh cast: density = cast grams ÷ cavity volume.
- Show sand, concrete and water in grams, plus the total.

## Etsy prompt and variants (decided)

- The Etsy prompt names the Codex skill **`etsy-stl-listings`** (`~/.codex/skills/etsy-stl-listings`). That skill works from a *pack*: `STL listings/<pack>/listing.md`, numbered images and a buyer ZIP, read by its `read_packs.py`. The Library's prompt should either give the item's exact file paths or export a pack in that shape. **Decided when built (step 3): exact file paths.** The prompt lists the STL and finished photos by absolute path (cover first) and tells Codex to build the skill's pack from them if needed. A pack export can come later if Codex struggles.
- Variants need only **price and stock** per option. They have no SKU or photos of their own.

## Still open

- Mold-making material: what is it (silicone, plaster…), its density and mix ratio (e.g. A:B)?
- Local website copy: it will be added inside the `Propagenza/` folder, next to `local-crm/`. It isn't there yet. Its stack is unknown until then. **Built (step 4):** the Update site prompt names it when `PROPAGENZA_SITE_DIR` is set and otherwise says "the local copy of our shop website".

## Proposed build order

1. Tests for what is already built (import, numbering, photos, search, cover).
2. Replace STL → old one to Trash. Auto-cover on first ready photo.
3. Listing fields: price, stock, variants, Etsy URL, site URL. To-dos with the Etsy **Prompt**.
4. **Update site** button with change log since last confirmed update. **Built:** per-listing to-do and prompt; the owner confirms with **Mark done on site**; the next prompt asks only for what changed since that confirmed snapshot.
5. Mold files and casting notes, then the two calculators using `forma`.
6. Read-only MCP lookup over the same catalog functions.
