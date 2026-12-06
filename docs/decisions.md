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

## Concrete mix (decided)

- Dry mix is **1 part sand : 1 part concrete** by weight.
- Water is **20 g per 100 g of dry mix** (20% of dry weight).
- Calculation per cast: cavity volume (cm³, from `forma`) × wet-mix density = wet grams. Dry = wet ÷ 1.2. Sand = concrete = dry ÷ 2. Water = dry × 0.2. Then × number of casts × (1 + waste %).
- Wet-mix density is a setting. It defaults to **2.2 g/cm³** (typical sand-cement mortar), which is an assumption. Calibrate it by weighing one fresh cast: density = cast grams ÷ cavity volume.
- Show sand, concrete and water in grams, plus the total.

## Etsy prompt and variants (decided)

- The Etsy prompt names the Codex skill **`etsy-stl-listings`** (`~/.codex/skills/etsy-stl-listings`). That skill works from a *pack*: `STL listings/<pack>/listing.md`, numbered images and a buyer ZIP, read by its `read_packs.py`. The Library's prompt should either give the item's exact file paths or export a pack in that shape. Decide which when the prompt is built.
- Variants need only **price and stock** per option. They have no SKU or photos of their own.

## Still open

- Mold-making material: what is it (silicone, plaster…), its density and mix ratio (e.g. A:B)?
- Local website copy: it will be added inside the `Propagenza/` folder, next to `local-crm/`. It isn't there yet. Its stack is unknown until then, and the **Update site** prompt will point at it once it exists.

## Proposed build order

1. Tests for what is already built (import, numbering, photos, search, cover).
2. Replace STL → old one to Trash. Auto-cover on first ready photo.
3. Listing fields: price, stock, variants, Etsy URL, site URL. To-dos with the Etsy **Prompt**.
4. **Update site** button with change log since last confirmed update.
5. Mold files and casting notes, then the two calculators using `forma`.
6. Read-only MCP lookup over the same catalog functions.
