# Local CRM for listing assets

Architecture and feature plan · Draft for the first interview

## Run the local library

On the Mac, double-click [Launch.command](Launch.command). The first setup installs the Python packages. Later launches, browsing and imports work offline. The Library opens at `http://127.0.0.1:8765` and keeps its catalog and files under `local/`.

Choose **Add asset**, select an STL and a collection, then choose **Physical**, **Digital**, or **Both**. Review the assigned filename before saving. Open the resulting item to add raw or finished photos, choose a physical cover, add a website title or SKU, or open the model in your default slicer. The STL uses the Mac’s file association. To select a particular slicer from Terminal, run `PROPAGENZA_SLICER=BambuStudio ./Launch.command`.

Add asset also takes a whole product folder: the first STL becomes the model (choose another later with **Make main**), other STLs become parts, images become finished photos, and README/text files fill the item's Info. This build covers the first local import and lookup milestone. Later file revisions, visually similar photo detection, checklist prompts, mold calculators, website handoffs, MCP and printer submission remain in the plan below.

The main question this app should answer is **“Someone wants Modern Vase 3. Where is everything I need to make it?”** The owner should be able to type the name from the website and reach the tested print file, the mold, photos and listing details from one result.

## Submit designs for review

Open **Review** to find the exact path to the inbox at `local/review/`. Copy that path and the **Forma project** or **STL for Etsy** submission instructions from the page. Drop one folder per design in Finder, or drop a standalone STL. Use `main.stl` for the primary model when sending several STLs in a folder.

Refresh **Review**, select one or more designs, and add revision notes before choosing **Copy revision prompt**. The prompt includes each design's local path and a link to the Review page on this Mac. Save revised submissions in new, versioned folders.

Choose **Move to collection** to import approved designs into a sub-collection. The CRM imports the models, images and text notes and keeps the complete original submission under **Files & notes → Open original review files**.

## Find a product and fulfill a request

1. Type `modern vase 3` into the app's main search. Search both projects using the website listing title, internal name, aliases and SKU when available. Rank exact titles first, ignore capitalization and preserve model numbers. Show a thumbnail and the physical and digital options so the owner can recognize the right design.
2. Choose **Open in default slicer** to open the saved 3MF project for the selected revision, or its STL if there is no project. **Send to printer** is available when the library contains G-code confirmed for that revision and the target printer. Pressing it sends that file through the configured printer connection. Opening a model in the slicer and sending a print are separate actions. Record the printer, material and file revision used for a successful print.
3. Open **Mold** to see the related mold or master files, the physical mold's storage location if recorded, casting notes and saved batch calculations. A mold used by several designs can have one record linked to each. The same item page gives access to photos, price, stock, storefront links and outstanding tasks.

Apply the naming rule to every managed file type. For example, `modern-vase-3-body-r02.stl` and `modern-vase-3-mold-left-r01.stl` preserve the product name, identify each part and distinguish its revision. The “3” belongs to the public product name. Keep revision number and print-test status in separate catalog fields so importing a new file cannot change which product a customer asked for.

## Print files found in the shop's Etsy folder

The owner uses Bambu Lab. All four 3MF projects inspected under `Stl for etsy/work/` specify the **Bambu Lab X2D** preset, **0.4 mm** nozzle and **PLA**. The shop's printer notes identify Bambu Studio and the saved 0.20 mm Standard process. Store these as this shop's profile. Other installations can use their own printer and default slicer.

Three of the four projects contain `Metadata/plate_1.gcode`. The fourth contains a model project without a sliced plate. The importer should inspect the 3MF contents and associate each plate with its project, file revision and printer preset. Standalone files named `plate_1.gcode` recur in different folders, so filename alone cannot identify a print job.

The integrated-ring v2 project contains sliced G-code, and the owner's later note explicitly rejects that design revision. Use this as an acceptance case. The app should show the slice in its history and keep **Send to printer** unavailable for the rejected revision. Track slice availability, owner confirmation and successful physical prints separately. The owner confirmed the Bambu printer uses Wi-Fi. Verify the supported job submission route and printer acknowledgement on the actual setup during integration. [Shop printer notes](</Users/polinaeliashevich/Documents/Stl for etsy/PRINTER-FIT-NOTES.md>) · [Example sliced project](</Users/polinaeliashevich/Documents/Stl for etsy/work/base-v2-print/base-v2-only.3mf>)

## Automatic collection numbering


If *Modern Collection* already contains designs 1, 2 and 3, dropping a new STL creates **Modern Collection 4** and saves its library copy as `Modern Collection 4.stl`. The importer records the original filename for lookup. The owner can add a different storefront title and find the item by either name.

Assign one collection number per new design. Its photos, mold parts, model revisions and linked physical or digital listing keep that number. For example, a finished photo could be `Modern Collection 4-front.jpg`. The next new design becomes **Modern Collection 5**.

Store the highest issued number per collection and reserve the next one in the transaction that creates the design. A deleted item leaves a gap. Check for a name collision before saving a file so a new import preserves existing files. A retried import that already created a design returns that design.

## Projects and related listings

This shop has two projects, **Physical objects** and **Digital downloads**. Each has its own collections, subcollections and item records. Other shops can name and organize their own projects.

During asset creation, choose **Digital**, **Physical**, or **Both**. Both creates a linked pair in the corresponding projects from one STL upload. Each listing keeps its own price, quantity, tasks, publication photos and storefront URLs.

| Open listing | Counterpart exists | Counterpart is missing |
| --- | --- | --- |
| Digital | **Go to physical version** | **Create physical version** |
| Physical | **Go to digital version** | **Create digital version** |

Creating a counterpart uses the existing design and model. If a suitable listing already exists, **Link existing listing** can pair the two records. Other related variants remain accessible under **Related listings**.

## From one STL to an asset

1. Drop a tested STL, choose Digital, Physical or Both, and select its collection. Use the next collection number for the item and model filename. Store the model once under `local/`, generate its preview and create the selected listing or listings.
2. Open the asset later and choose **Add raw photos**. Drop one image or a whole batch. The app creates `photos/raw/` automatically, checks for duplicates and copies the full-resolution files. **Add finished photos** uses `photos/ready/`. An optional single-product folder import can also collect models, photos, production files and listing text for this item.
3. Read supported description files, show their text and extract candidate listing URLs. Copy the files into the item's library folders and record their original relative paths in the catalog. Let the owner select the listing description when several candidates exist.
4. The digital listing shows a render of its current STL. The physical listing shows the finished product photo chosen as its cover. Until it has a cover photo, show the STL render. Choosing a physical cover updates the physical preview and leaves the digital listing on its STL render. If several models could represent the item, let the owner select the preview model.
5. Open the item to see its current files, price, quantity, storefront links and outstanding tasks together. An item can exist locally before it has a public listing.
6. On a later folder import, propose matches by relative path and checksum. Skip identical files, offer changed files as revisions and ask about ambiguous matches. Let the owner choose which revision is current and keep the earlier versions accessible.

During import, show original and proposed filenames side by side. For example, the owner could name the item *Fire Hydrant Planter* and accept or edit the suggestion `fire-hydrant-planter-front.jpg` for `IMG_4821.jpg`. Apply the approved names to the library copies, preserve extensions and keep the source names in the file log. The naming pattern is a shop preference.

## Finding an item's photos

Search for an item by name and open **Photos**. The gallery shows raw shots and ready-to-publish images, identifies the selected cover and lets the owner open a full-resolution image, copy its local path or reveal it in Finder. The library owns the full-size files so moving the original shoot folder leaves the gallery usable.

For each photo, compute a SHA-256 content hash and check both the batch and the library. Show each result as saved, already present, or failed. Identical bytes with a different filename count as an exact match. On the same item and in the same photo role, verify the existing local copy before skipping it. For a match elsewhere, identify its location and allow a copy in the current item's folder. Different files with the same proposed name receive distinct paths. Crops and edited exports are distinct files under this rule.

Report a successful save after verifying the local file and recording it in the catalog. At that point the owner can delete the external source and still open the original-resolution image from the asset.

Also flag visually similar photos, such as resized or recompressed exports, as possible duplicates. Show the candidate images together and let the owner decide whether to keep the new file.

Use readable project and item folders. For example, a finished image could live at `local/projects/physical-objects/fire-hydrant-planter/photos/ready/fire-hydrant-planter-front.jpg`, with the original shoot under the same item's `photos/raw/`. Collections organize the catalog, so reclassifying an item can leave its file paths stable. Keep earlier photo revisions in a version-history subfolder and show the current versions by default.

## What the item tells the owner to do next

| What the item record shows | Task | What resolves it |
| --- | --- | --- |
| Etsy is selected for this item and its listing URL is empty | Create Etsy listing · **Prompt** | Save the Etsy listing URL on the item. |
| The item has raw photos and requires a finished product photo | Prepare listing photos · **Prompt** | Select a ready-to-publish photo for this item. |
| A website field or selected publication asset has changed | Update website · **Prompt** | Record which changes were applied to the website. |

The **Prompt** button proposes a ready-to-copy instruction for Codex. Each shop configures the skill for each task. The CRM fills in the item name, task, exact local paths for the relevant file versions, and the expected result. For example, a digital STL shop can configure its Etsy task to say “Use the etsy-stl-listings skill to prepare a draft for Fire Hydrant Planter. Use the model, description and cover photo at the paths below. Return the listing URL so I can save it on this item.” Generating the prompt leaves the task open until its completion condition is met.

## Feature scope

| Area | Proposed first release |
| --- | --- |
| Collections and subcollections | Select or create either level during import. Browse items by collection, subcollection or title. |
| Item checklist | Show which materials are present and what still needs work. Make requirements configurable per shop and item type. A generated model thumbnail can satisfy a library-preview requirement while a finished product photo is still needed for publication. |
| Price and quantity | Store a price, currency and available quantity per item. Distinguish a quantity of zero (out of stock) from an empty field (unknown). Confirm variant and digital-download rules during the interview. |
| File library | Drag in multiple files or use a file picker. Show progress and per-file results. Preserve original filenames and provide **Open** and **Reveal in Finder** actions. |
| Asset versions | Keep originals for every revision. Show current and newest versions, revision history and an explicit way to change the current version. |
| File reading and previews | Display images locally, including a full-size view. Render binary and ASCII STL with rotate, pan, zoom and reset. Read text and G-code in a size-limited viewer. For 3MF and other file types, show metadata and offer external opening. |
| Links | Save a labeled URL beside the files, for example a storefront listing or supplier page. Keep URLs available offline and open their destinations when connected. |
| Mold and concrete calculator | Estimate mold-making material and concrete per batch, with visible units, allowances and assumptions. Save the inputs and result with the listing so a batch can be repeated. |
| Backup and portability | Offer a consistent whole-library backup and restore into a fresh installation. Verify that restored listings, current-version choices and original files agree. |

## Proposed local architecture

Start with a single-user app launched on a Mac. A local service listens on the loopback interface and opens the interface in the default browser. Bundle the interface and STL viewer with the app so importing, searching, previewing and calculating work offline. A storage layer owns all reads and writes. This keeps the shop’s data independent of the launcher and interface.

**Proposed stack.** Use Python with FastAPI for file import, naming, duplicate checks, catalog queries and macOS actions such as opening the slicer. Use SQLite for the catalog and regular folders for the full-size files. Build the browser interface in HTML, CSS and JavaScript. Bundle Three.js locally for interactive STL previews. Both the browser and the planned MCP tools use the same Python catalog functions.

**Launch and interaction.** Double-click `Launch.command` to open the Library in the default browser on `localhost`. Dropping a file sends it to the local Python service. Once that service verifies the copy and saves the catalog entry, the browser displays the saved filename and preview. Clicking **Reveal in Finder** or **Open in default slicer** sends the selected file's ID to the service, which resolves its library path and opens it on the Mac.

Store the whole library in the project's `local/` directory. When the repository is created, its root `.gitignore` must include `/local/` from the first commit, covering the catalog, models, photos, previews, staging files and local backups. The future project root has two visible files, the README and launcher.

```text
local-crm/
  README.md
  Launch.command
  app/                  interface, local service and bundled viewer
  scripts/              setup and maintenance
  local/
    catalog.sqlite      listings, relationships, settings and version choices
    projects/           full-size photos and other assets by project and item
    previews/           regenerable thumbnails and preview data
    staging/            incomplete imports
    backups/            user-created library snapshots
```

**Catalog.** Projects contain collections, and a collection can have a parent collection. Each design has a stable ID and a model history. A design can have one digital and one physical listing, each with its own current model selection, cover, price, quantity, description, checklist and storefront links. Creating both listings commits the pair together. Creating a missing counterpart a second time opens the existing record. Keep additional related-listing links separately so the counterpart buttons have a single destination. File versions retain their source-relative path, storage path, original filename, size, checksum and import time.

**Item activity log.** Save a dated event alongside each catalog change in the same database transaction. Show files added or renamed, versions selected, and edits to listing text, links, price and quantity. Each event identifies the affected field or file version so a website prompt can reference the exact change.

**Import integrity.** Stage each copy, verify its bytes, then move it into place before committing its catalog entry and current-version choice in one database transaction. A failed import leaves the previous version current. On restart, reconcile interrupted imports and unreferenced staged files. Previews can be regenerated from originals. A preview failure leaves the uploaded file accessible.

**Portability and resale.** Store relative paths and a database schema version. Ship an empty catalog. Shop names, collection names, material densities and mix yields belong to the user's library. Keep marketplace links generic so a listing can point to any storefront.

## Local access for AI assistants

Use the same catalog queries for the app and a small local Model Context Protocol (MCP) server. This lets an assistant answer “Find Modern Vase 3, give me its tested print file, and tell me where its mold is stored” from the owner's records. A local MCP server can communicate with a client on the same machine over standard input and output. [MCP architecture overview](https://modelcontextprotocol.io/docs/learn/architecture)

| Proposed lookup | What the assistant gets |
| --- | --- |
| `search_items(query)` | Ranked matches with stable IDs, public titles, project types and SKUs. Return the candidates when a name is ambiguous. |
| `get_item(item_id)` | Listing details, counterpart ID, photos, stock, tasks and linked mold records with their recorded locations. |
| `get_files(item_id, role, status)` | The matching file versions with their roles, revisions, verified local paths and print-test status. Return an empty result when the requested file is missing. |
| `get_changes(item_id, since)` | Dated changes for the item's activity log and website handoff prompts. |

Return structured fields with units where applicable and explicit values for missing data. Lookups read the live catalog so an assistant sees the same selected revisions as the owner. The initial MCP scope is lookup and retrieval. Printer handoff is a separate user action.

## Updating the shop website

Open the listing and choose **Build website page** under **To do**. The CRM runs the sibling Propagenza checkout's exporter against the live library and writes that listing's HTML and public images to the source folder selected in **Site preview**. The exporter uses the storefront's title and image rules. Etsy supplies live prices and availability.

Choose **Preview product page** to inspect the generated item. Choose **Copy prompt** to give a local agent the website path, format, collection, subcollection, prepared product card and sitemap location. After the agent connects the links, review the result and choose **Mark links checked**. Edits made after the build stay pending for the next update.

The website integration belongs in a replaceable connector so another shop can connect its own site. The site's platform and supported update method are still open. Live API updates are a later option. Before enabling automatic quantity updates, decide how online orders reach the local catalog so a stale local quantity cannot undo a sale.

## What the calculators need to know

| Job | Proposed calculation | Input to confirm |
| --- | --- | --- |
| Make a poured mold around a master | Subtract the volume displaced by the master and any inserts from the mold box's internal fill volume. Apply the chosen waste allowance. Convert volume to mass using the mold material's density. | How the shop measures displacement, which mold materials it uses, and whether it needs component weights from a supplier's mix ratio. |
| Cast concrete in an existing mold | Multiply the net cavity volume by the number of casts and apply the chosen waste allowance. Divide by the product's stated yield per bag to estimate bags required. | How the shop measures cavity volume, whether it batches by weight or bag, and which units it uses at the bench. |

Start with manually entered measurements. STL files have no declared physical unit. If the interview calls for mesh-derived volume, ask for the model unit and check that the mesh encloses a valid volume before using it. Save the measurements, units and material values used for each estimate.

## First screen design

**Library.** Put search and **Add asset** at the top. Show the project and collection tree on the left. Each search result shows the product name used on the website, its thumbnail, and links to the physical or digital version. Entering a product name searches across both projects by default.

**Add asset.** Drop the STL, choose Digital, Physical or Both, and pick the collection. Show the resulting item name and local filename before saving. After import, open the new item with its preview and an **Add photos** action.

**Item.** Start on **Overview** for the preview, main STL and open to-dos. Use **Photos**, **Files & notes**, **Listing** and **Manage** for the rest of the record. The [CRM product page design guide](docs/sunny-card-theatre.md#propagenza-crm-product-page) explains the layout and where to find each action.

The first build milestone is the complete local path from STL import to collection numbering, photo import, search and opening the chosen file in the default slicer. Use a disposable example collection to verify that the asset still works after its source files are moved.

## Questions for later milestones

1. **How is the physical cover chosen?** Should the first finished photo automatically become the cover, or should the STL preview stay until the owner picks a cover?
2. **How does a revision become current?** If you receive a new STL today but yesterday's version is the last successful print, which should the listing show first? Should the app flag the 3MF and G-code made from the older model?
3. **How are variants organized?** Do color or size variants need their own item records or separate entries on a listing?
4. **What does “read” mean at your desk?** Which files must open inside the app? Is opening 3MF in your slicer sufficient, and do you use G-code as text or need a toolpath preview? What is the largest file you regularly use?
5. **Describe one mold pour and one concrete batch.** Which measurements do you start with, what does the material label give you, and what number and unit do you want on screen before mixing?
6. **Who uses the library?** Which computers will use it, and do you need to move it on an external drive?

## Decision sequence

1. **Interview and scope.** Use one STL, a photo batch and sample calculator inputs. Agree on duplicate detection, checklist requirements, naming rules and how the owner confirms a website update.
2. **Design.** Use that example to sketch the collection browser, listing detail, version replacement flow and calculator. Review the workflow with the owner.
3. **Repository and build.** After design review, initialize the repository, add the launcher and implement an end-to-end listing workflow. Use the agreed calculator examples as acceptance checks.
4. **First-release check.** Import one tested design and approve its filenames. Verify the file log and the missing Etsy link task. Generate its prompt and check that the skill and file paths are correct. Save the listing link and verify that the task closes. After a confirmed website update, change the price and verify that the next prompt requests only that change. Restart offline, inspect the STL, switch a version, reproduce the agreed batch estimate and restore the library into a clean copy of the app.
5. **Photo and storage check.** Create an asset from a lone STL and add photos afterward. Upload a renamed duplicate and two different images with the same filename. Verify the gallery contents, remove the external test copies, restart, and open the full-size images from the asset. Confirm Git ignores both the catalog and a nested photo with `git check-ignore`.
6. **Counterpart and preview check.** Try each creation choice. Open both sides of a pair, create a missing counterpart, and confirm the model can be opened from either side. Add a physical cover and verify the digital preview still shows the STL. Remove the cover and verify the physical preview falls back to the model render.
7. **Customer lookup check.** Give Modern Vase 3 a website title that differs from its internal name, a mold location, a tested model revision and a newer untested revision. Search by the website title in the app and through MCP. Both should identify the same design, return the tested file for a print request and report the recorded mold location.
8. **Numbering and print check.** Start with designs 1–3 and import a fourth. Verify its model filename, add two photos and a counterpart, then import a fifth design. Verify the fifth gets number 5. Open the fourth item in the default slicer. Confirm that sending requires an existing G-code file confirmed for that model revision and printer. Changing the model revision must not carry that confirmation forward.
