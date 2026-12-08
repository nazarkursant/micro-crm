const $ = (selector, parent = document) => parent.querySelector(selector);
const $$ = (selector, parent = document) => [...parent.querySelectorAll(selector)];
const element = (tag, text) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
};
const template = (name) => $("#" + name + "-template").content.firstElementChild.cloneNode(true);
const contentUrl = (id, version) => "/api/files/" + id + "/content" + (version ? "?v=" + version : "");
const listingApi = (id) => "/api/listings/" + id;
const listingLink = (id) => "#item/" + id;
const reviewLink = (name) => name ? "#review/" + encodeURIComponent(name) : "#review";
const inReview = () => location.hash === reviewLink() || location.hash.startsWith("#review/");
const projectNames = { physical: "Physical objects", digital: "Digital downloads" };
const listingNames = { physical: "Physical", digital: "Digital" };
const promptHints = {
  etsy: ["Etsy listing prompt", "Paste this into Codex. When it returns the Etsy link, save it under Price and links to close the to-do."],
  site: ["Connect website links", "The product page is ready. Copy this prompt into your local agent to connect it to the shop."],
};
let sitePrompt;

const view = $("#view");
const search = $("#search");
const assetDialog = $("#asset-dialog");
const assetForm = $("#asset-form");
const assetCollection = $("#asset-collection");
const collectionDialog = $("#collection-dialog");
const collectionForm = $("#collection-form");
const photoDialog = $("#photo-dialog");
const photoForm = $("#photo-form");
const modelDialog = $("#model-dialog");
const modelForm = $("#model-form");
const previewButton = $("#site-preview");
const previewSettings = $("#site-preview-settings");
const previewDialog = $("#site-preview-dialog");
const previewForm = $("form", previewDialog);
const openPreview = $("[data-open-preview]", previewForm);
let sitePreview = {};

let collections = [];
let collectionColors = [];
const colorNames = {
  "#f6c945": "Honey", "#f29e4c": "Apricot", "#ef8a8a": "Rose", "#e58fc4": "Orchid", "#b39ddb": "Lavender",
  "#7fa7e8": "Cornflower", "#6cc4c9": "Sea glass", "#8fcf8a": "Leaf", "#c2a27a": "Sand", "#9aa1a8": "Pebble",
};
let selectedCollection = "";
let selectedProject = "";
let navigation = 0;
let viewer;
let toastTimer;
let modelFile;
let importKey;
// A folder import: the main STL plus other parts, images and text files, and what has been saved so far.
let folder;
let photoBatch;
let replacement;
let viewerPromise;

function viewerModule() {
  viewerPromise ??= import("./model-viewer.js");
  return viewerPromise;
}

async function api(path, body, method = "POST") {
  const options = {};
  if (body !== undefined) {
    options.method = method;
    options.headers = { "X-Propagenza-Request": "library" };
    if (body instanceof FormData) {
      options.body = body;
    } else {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
  }
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) {
    const error = new Error(typeof result.detail === "string" ? result.detail : "Check the information and try again.");
    error.status = response.status;
    throw error;
  }
  return result;
}

function toast(text) {
  const line = $("#toast");
  line.textContent = text;
  line.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { line.hidden = true; }, 5500);
}

function message(form, text = "", error = false) {
  const line = $(".form-message", form);
  line.hidden = !text;
  line.textContent = text;
  line.classList.toggle("error", error);
}

function busy(form, active) {
  form.dataset.busy = active ? "true" : "false";
  for (const node of $$("button, input, select", form)) node.disabled = active;
}

function showSiteFolder(status) {
  sitePreview = status;
  previewSettings.hidden = !status.path;
  openPreview.hidden = !status.available;
  $("[data-site-folder]", previewForm).textContent = status.path || "Choose the website folder containing index.html.";
  message(previewForm, status.path && !status.available ? "This folder is unavailable. Choose the website folder again." : "", true);
}

function showPreviewSettings() {
  showSiteFolder(sitePreview);
  previewDialog.showModal();
}

previewButton.onclick = () => {
  if (sitePreview.available) window.open(openPreview.href, "_blank", "noopener");
  else showPreviewSettings();
};
previewSettings.onclick = showPreviewSettings;
openPreview.onclick = () => {
  if (previewForm.dataset.busy === "true") return false;
  previewDialog.close();
};
previewForm.onsubmit = async (event) => {
  event.preventDefault();
  busy(previewForm, true);
  openPreview.hidden = true;
  message(previewForm, "Choose a folder in the macOS picker.");
  try {
    const status = await api("/api/site-preview/folder", {});
    showSiteFolder(status);
    if (!status.cancelled) openPreview.focus();
  } catch (error) {
    showSiteFolder(sitePreview);
    message(previewForm, error.message, true);
  } finally {
    busy(previewForm, false);
  }
};

api("/api/site-preview").then(showSiteFolder).catch((error) => toast(error.message)).finally(() => {
  previewButton.disabled = false;
});

function go(id) {
  const hash = id ? listingLink(id) : "";
  if (location.hash === hash) render();
  else if (id) location.hash = hash;
  else {
    history.pushState(null, "", location.pathname);
    render();
  }
}

function branch(parent = null) {
  return collections.filter((collection) => collection.parent_id === parent);
}

// With Physical or Digital chosen, the sidebar shows only sub-collections holding listings of that kind,
// and only the top-level collections that have such a sub-collection.
function holdsKind(collection, kind) {
  if (!kind) return true;
  return collection[kind] > 0 || branch(collection.id).some((child) => holdsKind(child, kind));
}

function visibleBranch(parent = null) {
  return branch(parent).filter((collection) => holdsKind(collection, selectedProject));
}

function collectionById(id) {
  return collections.find((collection) => collection.id === Number(id));
}

// The STL preview takes the collection's colour; without one the viewer uses its default.
function modelColor(collectionId) {
  return collectionById(collectionId)?.effective_color || "";
}

// A collection's colour on any element: --collection-color drives the sidebar dot, the card tint and the chips.
function paint(node, collectionId) {
  const color = collectionById(collectionId)?.effective_color;
  node.toggleAttribute("data-colored", Boolean(color));
  if (color) node.style.setProperty("--collection-color", color);
  else node.style.removeProperty("--collection-color");
}

function fillSwatches(form, selected, parentId) {
  const fieldset = $("[data-swatches]", form);
  const inherited = parentId ? collectionById(parentId)?.effective_color : "";
  const choices = [["", "No colour"], ...collectionColors.map((color) => [color, colorNames[color] || color])];
  const grid = element("div");
  grid.className = "collection-swatches";
  grid.append(...choices.map(([value, label]) => {
    const option = element("label");
    option.className = "collection-swatch";
    if (value) option.style.setProperty("--collection-color", value);
    const input = element("input");
    input.type = "radio";
    input.name = "color";
    input.value = value;
    input.checked = value === (selected || "");
    option.append(input, element("span", label));
    return option;
  }));
  const hint = element("p", inherited
    ? "No colour uses " + (colorNames[inherited] || inherited) + " from the parent collection."
    : parentId ? "No colour uses the parent collection's colour when it has one." : "Sub-collections without their own colour use this one.");
  hint.className = "field-hint";
  fieldset.replaceChildren(element("legend", "Colour"), grid, hint);
}

function chosenColor(form) {
  return $("input[name=color]:checked", form)?.value ?? "";
}

function renderNavigation() {
  for (const button of $$("[data-kind]", $("#projects"))) {
    button.setAttribute("aria-pressed", String(!inReview() && button.dataset.kind === selectedProject));
  }
  if (inReview()) $("#review-link").setAttribute("aria-current", "page");
  else $("#review-link").removeAttribute("aria-current");
  const tree = $("#collection-tree");
  const shown = visibleBranch();
  if (shown.length || !selectedProject) tree.replaceChildren(...shown.map(collectionNode));
  else {
    const empty = element("li", "No collections with " + listingNames[selectedProject].toLowerCase() + " listings yet.");
    empty.className = "collection-empty";
    tree.replaceChildren(empty);
  }
}

function collectionNode(collection) {
  const row = element("li");
  const button = element("button", collection.name);
  button.type = "button";
  const selected = String(collection.id) === selectedCollection;
  button.setAttribute("aria-pressed", String(selected));
  button.addEventListener("click", () => {
    selectedCollection = selected ? "" : String(collection.id);
    search.value = "";
    go();
  });
  const edit = element("button", "⋯");
  edit.type = "button";
  edit.className = "collection-edit";
  edit.title = "Edit collection";
  edit.setAttribute("aria-label", "Edit collection " + collection.name);
  edit.onclick = () => openEditCollection(collection);
  const dot = element("span");
  dot.className = "collection-dot";
  dot.setAttribute("aria-hidden", "true");
  button.prepend(dot);
  paint(button, collection.id);
  const line = element("div");
  line.className = "collection-row";
  line.append(button, edit);
  row.append(line);
  const children = visibleBranch(collection.id);
  if (children.length) {
    const list = element("ul");
    list.append(...children.map(collectionNode));
    row.append(list);
  }
  return row;
}

async function refreshCollections() {
  if (!collectionColors.length) collectionColors = await api("/api/collection-colors");
  collections = await api("/api/collections");
  renderNavigation();
}

function attachPreview(container, imageUrl, modelUrl, color) {
  const img = $("img", container);
  const placeholder = $("span", container);
  function show(url) {
    img.addEventListener("load", () => { img.hidden = false; placeholder.hidden = true; }, { once: true });
    img.src = url;
  }
  const observer = new IntersectionObserver(async ([entry]) => {
    if (!entry.isIntersecting) return;
    observer.disconnect();
    const renderStl = async () => {
      if (!modelUrl) return;
      try {
        const module = await viewerModule();
        if (img.isConnected) show(await module.thumbnail(modelUrl, color));
      } catch {
        // Keep the STL link available on computers without WebGL.
      }
    };
    if (imageUrl) {
      img.addEventListener("error", renderStl, { once: true });
      show(imageUrl);
    } else {
      await renderStl();
    }
  }, { rootMargin: "180px" });
  observer.observe(container);
}

async function renderLibrary(turn) {
  const params = new URLSearchParams({ q: search.value, kind: selectedProject });
  if (selectedCollection) params.set("collection_id", selectedCollection);
  const results = await api("/api/listings?" + params);
  if (turn !== navigation) return;

  const section = template("library");
  const filtered = Boolean(search.value || selectedProject || selectedCollection);
  section.toggleAttribute("data-overview", !filtered);
  const selected = collections.find((collection) => String(collection.id) === selectedCollection);
  $("h1", section).textContent = selected?.name || projectNames[selectedProject] || "Library";
  const grouped = groupDesigns(results);
  $("[data-count]", section).textContent = grouped.size + (grouped.size === 1 ? " design" : " designs");
  const grid = $("[data-grid]", section);
  for (const items of grouped.values()) {
    const item = search.value.trim() ? items[0] : items.find((entry) => entry.kind === "physical") || items[0];
    const card = template("card");
    const preview = $(".catalog-preview", card);
    const title = $(".card-title", card);
    title.href = preview.href = listingLink(item.id);
    title.textContent = item.title || item.name;
    preview.setAttribute("aria-label", "Open " + title.textContent);
    $(".card-collection", card).textContent = item.collection;
    paint($(".card-collection", card), item.collection_id);
    paint(card, item.collection_id);
    const other = item.kind === "physical" ? "digital" : "physical";
    const links = { [item.kind]: item.id, [other]: item.counterpart_id };
    for (const kind of ["physical", "digital"]) {
      if (!links[kind]) continue;
      const link = element("a", listingNames[kind]);
      link.href = listingLink(links[kind]);
      $(".listing-links", card).append(link);
    }
    grid.append(card);
    attachPreview(preview, item.cover_id && contentUrl(item.cover_id),
      contentUrl(item.model_id, item.model_sha), modelColor(item.collection_id));
  }
  if (!grouped.size) {
    const empty = $(".empty", section);
    empty.hidden = false;
    $("h2", empty).textContent = filtered ? "No designs found" : "Your library is empty";
    $("p", empty).textContent = filtered ? "Try a different search or add an STL to this collection." : "Add an STL to start a design. You can bring in photos later.";
    const add = $("button", empty);
    if (filtered) add.textContent = "Add asset";
    add.onclick = openAsset;
  }
  view.replaceChildren(section);
}

function groupDesigns(items) {
  const groups = new Map();
  for (const item of items) {
    if (!groups.has(item.design_id)) groups.set(item.design_id, []);
    groups.get(item.design_id).push(item);
  }
  return groups;
}

async function fileAction(file, action) {
  try {
    await api("/api/files/" + file.id + "/" + action, {});
    toast({ slicer: "Sent to the default slicer.", reveal: "Revealed in Finder.", open: "Opened in the default photo app." }[action]);
  } catch (error) {
    toast(error.message);
  }
}

async function copyPath(file) {
  try {
    const { path } = await api("/api/files/" + file.id + "/path");
    await navigator.clipboard.writeText(path);
    toast("Copied the local file path.");
  } catch (error) {
    toast(error.message);
  }
}

async function showModel(detail, item, turn) {
  if (turn !== navigation) return;
  const stage = $(".preview-stage", detail);
  stage.replaceChildren(element("p", "Loading STL…"));
  $("[data-model]", detail).hidden = true;
  try {
    const module = await viewerModule();
    const model = await module.attachViewer(stage, contentUrl(item.model.id, item.model.sha256), modelColor(item.collection_id));
    if (turn !== navigation) {
      model.dispose();
      return;
    }
    viewer = model;
    const reset = $("[data-reset]", detail);
    reset.hidden = false;
    reset.onclick = model.reset;
    $(".viewer-tip", detail).textContent = "Drag to rotate · Right-drag to pan · Scroll to zoom";
  } catch {
    if (turn === navigation) stage.replaceChildren(element("p", "The STL preview is unavailable. Open the saved file in your slicer."));
  }
}

function showCover(detail, item, cover, turn) {
  const stage = $(".preview-stage", detail);
  const image = element("img");
  image.alt = "Cover photo for " + (item.title || item.name);
  stage.replaceChildren(image);
  image.addEventListener("error", () => showModel(detail, item, turn), { once: true });
  image.src = contentUrl(cover.id);
  $(".viewer-tip", detail).textContent = "Physical listing cover";
  const model = $("[data-model]", detail);
  model.hidden = false;
  model.onclick = () => {
    $(".viewer-tip", detail).textContent = "";
    showModel(detail, item, turn);
  };
}

function photoCard(item, photo) {
  const card = template("photo");
  const preview = $(".photo-preview", card);
  const img = $("img", preview);
  preview.href = contentUrl(photo.id);
  preview.setAttribute("aria-label", "Open full-size " + photo.name);
  img.addEventListener("error", () => {
    preview.hidden = true;
    const open = $("[data-open]", card);
    open.hidden = false;
    open.setAttribute("aria-label", "Open " + photo.name);
    open.onclick = () => fileAction(photo, "open");
  });
  img.src = preview.href;
  $(".photo-name", card).textContent = photo.name;
  $("[data-copy]", card).onclick = () => copyPath(photo);
  $("[data-reveal]", card).onclick = () => fileAction(photo, "reveal");
  $("[data-delete]", card).onclick = () => confirmDelete({
    title: "Delete photo?",
    text: "This photo leaves the Library and goes to the macOS Trash."
      + (item.cover_id === photo.id ? " It is the cover, so the listing will have no cover until you choose one." : ""),
    items: [photo.name],
    path: "/api/files/" + photo.id,
    done: "Deleted " + photo.name + ". It is in the Trash.",
  });
  if (photo.role === "ready" && item.kind === "physical") {
    const button = $("[data-cover]", card);
    const active = item.cover_id === photo.id;
    button.hidden = false;
    button.textContent = active ? "Remove cover" : "Use as cover";
    if (active) $(".photo-name", card).append(" (Cover)");
    button.onclick = async () => {
      button.disabled = true;
      try {
        await api(listingApi(item.id) + "/cover", { file_id: active ? null : photo.id }, "PUT");
        render();
      } catch (error) {
        toast(error.message);
        button.disabled = false;
      }
    };
  }
  return card;
}

function fillPhotos(detail, item) {
  const gallery = $("[data-gallery]", detail);
  const physical = item.kind === "physical";
  const roles = physical ? [["ready", "Finished photos"], ["raw", "Raw photos"]] : [["ready", "Finished photos"]];
  for (const [role, name] of roles) {
    const group = element("section");
    group.className = "gallery-group";
    const header = element("div");
    header.className = "gallery-heading";
    const add = element("button", "Add " + name.toLowerCase());
    add.type = "button";
    if (role === "ready") add.className = "primary";
    add.onclick = () => openPhotos(item, role);
    header.append(element("h2", name), add);
    group.append(header);
    const photos = item.photos.filter((file) => file.role === role);
    if (photos.length) {
      const grid = element("div");
      grid.className = "photo-grid";
      grid.append(...photos.map((photo) => photoCard(item, photo)));
      group.append(grid);
    } else {
      group.append(element("p", role === "raw" ? "No raw photos added." : "No finished photos added."));
    }
    gallery.append(group);
  }
}

const dollars = (cents) => (cents === null || cents === undefined ? "" : (cents / 100).toFixed(2));
const count = (value) => (value === null || value === undefined ? "" : String(value));

const taskActions = {
  photos: (detail, item) => openPhotos(item, "ready"),
  etsy: (detail) => {
    $("#tab-listing", detail).click();
    const field = $(".sales-form", detail).elements.etsy_url;
    field.scrollIntoView({ block: "center" });
    field.focus({ preventScroll: true });
  },
};

const attributeTypes = { text: "Text", file: "File", image: "Image" };

function fillTasks(detail, item) {
  const open = $("[data-open-tasks]", detail);
  const completed = $(".completed-tasks", detail);
  const done = $(".task-list", completed);
  for (const task of item.tasks) {
    const row = element("li");
    const mark = element("span", task.done ? "✓" : "");
    mark.className = "task-mark";
    mark.setAttribute("aria-hidden", "true");
    const body = element("div");
    body.className = "task-body";
    const action = task.attribute ? openAttributeTask : !task.done && taskActions[task.id];
    const text = element(action ? "button" : "span", task.title);
    text.className = action ? "task-go" : "task-title";
    if (action) {
      text.type = "button";
      text.onclick = () => action(detail, item, task, text);
    }
    row.append(mark, body);
    body.append(text);
    if (task.attribute) {
      const type = element("span", attributeTypes[task.attribute.type]);
      type.className = "task-state";
      body.append(type);
    }
    if (task.pending) {
      const note = element("span", task.pending.current
        ? "Prompt made " + when(task.pending.created_at) + ". Waiting for you to check the site."
        : "Prompt made " + when(task.pending.created_at) + ". Newer edits will need another update.");
      note.className = "task-note";
      body.append(note);
    }
    if (task.id === "site" || (!task.done && task.prompt)) {
      const actions = element("div");
      actions.className = "actions";
      const button = element("button", task.id === "site" ? "Build website page" : "Prompt");
      button.type = "button";
      button.onclick = () => openPrompt(item, task, button);
      actions.append(button);
      if (task.pending) {
        const confirm = element("button", "Mark links checked");
        confirm.type = "button";
        confirm.onclick = () => confirmSite(task.pending.id, confirm);
        actions.append(confirm);
      }
      body.append(actions);
    }
    (task.done ? done : open).append(row);
  }
  $("[data-tasks-empty]", detail).hidden = open.childElementCount > 0;
  completed.hidden = done.childElementCount === 0;
  $("summary", completed).textContent = `Completed (${done.childElementCount})`;
}

const attributeTaskDialog = $("#attribute-task-dialog");
const attributeTaskForm = $("#attribute-task-form");

function openAttributeTask(detail, item, task) {
  const { id, type, value, file } = task.attribute;
  const form = attributeTaskForm;
  const textInput = form.elements.value;
  const fileInput = form.elements.file;
  const upload = $("[data-attribute-upload]", form);
  const attachment = $("[data-attribute-attachment]", form);
  const submit = $("button[type=submit]", form);
  const isText = type === "text";
  form.reset();
  message(form);
  $("h2", form).textContent = task.title;
  $("[data-attribute-text]", form).hidden = !isText;
  textInput.value = value || "";
  textInput.required = isText && !task.done;
  upload.hidden = isText || Boolean(file);
  $("span", upload).textContent = attributeTypes[type];
  fileInput.accept = type === "image" ? "image/*" : "";
  fileInput.required = !upload.hidden;
  attachment.hidden = !file;
  submit.hidden = Boolean(file);
  if (file) {
    const link = $("a", attachment);
    link.textContent = file.name;
    link.href = contentUrl(file.id);
    link.download = file.name;
    $("button", attachment).onclick = () => {
      attributeTaskDialog.close();
      confirmDelete({
        title: "Remove attachment?",
        text: "The file goes to the Trash and the to-do reopens.",
        items: [file.name],
        path: "/api/files/" + file.id,
        done: "Removed the attachment.",
      });
    };
  }
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (file) return;
    const path = listingApi(item.id) + "/attributes/" + id;
    const body = isText ? { value: textInput.value.trim() } : new FormData(form);
    if (isText && !body.value && !task.done) {
      message(form, "Enter text to complete this to-do.", true);
      return;
    }
    busy(form, true);
    message(form, "Saving…");
    try {
      await api(path, body, isText ? "PUT" : "POST");
      attributeTaskDialog.close();
      render();
    } catch (error) {
      message(form, error.message, true);
    } finally {
      busy(form, false);
    }
  };
  attributeTaskDialog.showModal();
}

function optionRow(option = {}) {
  const row = template("option");
  row.querySelector("[name=option-name]").value = option.name || "";
  row.querySelector("[name=option-price]").value = dollars(option.price_cents);
  row.querySelector("[name=option-stock]").value = count(option.stock);
  $(".remove-option", row).onclick = () => {
    const list = row.parentElement;
    row.remove();
    $("[name=option-name]", list.lastElementChild || list.closest("form"))?.focus();
  };
  return row;
}

function fillSales(detail, item) {
  const form = $(".sales-form", detail);
  form.elements.price.value = dollars(item.price_cents);
  form.elements.stock.value = count(item.stock);
  form.elements.etsy_url.value = item.etsy_url;
  form.elements.site_url.value = item.site_url;
  for (const field of ["etsy_url", "site_url"]) {
    const link = $("a", form.elements[field].parentElement);
    link.hidden = !item[field];
    if (item[field]) link.href = item[field];
  }
  const list = $(".option-list", form);
  list.append(...item.variants.map((option) => optionRow(option)));
  $("[data-add-option]", form).onclick = () => {
    if (list.children.length >= 50) {
      toast("A listing can have up to 50 options.");
      return;
    }
    const row = optionRow();
    list.append(row);
    $("[name=option-name]", row).focus();
  };
  form.onsubmit = async (event) => {
    event.preventDefault();
    const values = {
      price: form.elements.price.value,
      stock: form.elements.stock.value,
      etsy_url: form.elements.etsy_url.value,
      site_url: form.elements.site_url.value,
      variants: $$(".option-row", list).map((row) => ({
        name: $("[name=option-name]", row).value,
        price: $("[name=option-price]", row).value,
        stock: $("[name=option-stock]", row).value,
      })),
    };
    const button = $("button[type=submit]", form);
    button.disabled = true;
    try {
      await api(listingApi(item.id) + "/sales", values, "PUT");
      toast(values.etsy_url && !item.etsy_url ? "Saved. The Etsy to-do is done." : "Saved price and links.");
      render();
    } catch (error) {
      toast(error.message);
      button.disabled = false;
    }
  };
}

function when(stamp) {
  const date = new Date(stamp.replace(" ", "T") + "Z");
  return Number.isNaN(date.getTime()) ? stamp : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

async function openPrompt(item, task, button) {
  const site = task.prompt === "site";
  if (site && !sitePreview.available) {
    showPreviewSettings();
    message(previewForm, "Choose the Propagenza source folder, then build the page from this listing.");
    return;
  }
  const label = button.textContent;
  button.disabled = true;
  if (site) button.textContent = "Building page…";
  try {
    const result = await api(listingApi(item.id) + (site ? "/build-site-page" : "/prompt/etsy"), site ? {} : undefined);
    if (location.hash !== listingLink(item.id)) return;
    const form = $("#prompt-form");
    const [title, hint] = promptHints[task.prompt];
    $("#prompt-dialog-title").textContent = title;
    $(".prompt-hint", form).textContent = hint;
    const preview = $("[data-preview-product]", form);
    preview.hidden = !site;
    if (site) preview.href = result.preview_url;
    sitePrompt = result.update_id;
    $("[data-confirm-site]", form).hidden = !sitePrompt;
    $("[data-confirm-site]", form).disabled = false;
    $("textarea", form).value = result.text;
    message(form);
    $("#prompt-dialog").showModal();
    if (site) render();
  } catch (error) {
    toast(error.message);
  } finally {
    button.textContent = label;
    button.disabled = false;
  }
}

async function confirmSite(updateId, button) {
  button.disabled = true;
  try {
    const result = await api("/api/site-updates/" + updateId + "/confirm", {});
    if ($("#prompt-dialog").open) $("#prompt-dialog").close();
    toast(result.up_to_date
      ? "Marked the links as checked."
      : "Marked the links as checked. Newer edits are waiting for the next website build.");
    render();
  } catch (error) {
    toast(error.message);
    button.disabled = false;
  }
}

$("[data-confirm-site]").onclick = (event) => confirmSite(sitePrompt, event.currentTarget);

$("[data-copy-prompt]").onclick = async () => {
  const form = $("#prompt-form");
  try {
    await navigator.clipboard.writeText($("textarea", form).value);
    message(form, "Copied. Paste it into your agent.");
  } catch {
    $("textarea", form).select();
    message(form, "Copying was blocked. The text is selected: press ⌘C.", true);
  }
};

function fillDanger(detail, item) {
  const kind = listingNames[item.kind].toLowerCase();
  const own = item.photos.map((photo) => photo.name);
  const single = $("[data-delete-listing]", detail);
  single.textContent = "Delete " + kind + " listing";
  single.hidden = !item.counterpart;
  single.onclick = () => confirmDelete({
    title: "Delete the " + kind + " listing?",
    text: item.name + " keeps its STL and its " + (item.kind === "physical" ? "digital" : "physical")
      + " listing. This listing's price, options, links and photos are removed; its photo folder goes to the Trash.",
    items: own.length ? own : ["No photos"],
    path: listingApi(item.id),
    done: "Deleted the " + kind + " listing of " + item.name + ".",
    next: item.counterpart.id,
  });
  $("[data-delete-design]", detail).onclick = () => confirmDelete({
    title: "Delete " + item.name + "?",
    text: "The whole design leaves the Library: the STL, the physical and digital listings and all their photos. "
      + "The files go to the macOS Trash. The number " + item.number + " won't be used again in " + item.collection + ".",
    items: [item.model.name, ...item.parts.map((part) => part.name), ...own, ...(item.counterpart ? ["All photos of the " + (item.kind === "physical" ? "digital" : "physical") + " listing"] : [])],
    path: listingApi(item.id) + "/design",
    done: "Deleted " + item.name + ". Its files are in the Trash.",
    next: null,
  });
}

const moveDialog = $("#move-dialog");
const moveForm = $("#move-form");
let moving;

function fillMove(detail, item) {
  const others = collections.filter((collection) => collection.id !== item.collection_id);
  const button = $("[data-move]", detail);
  button.disabled = !others.length;
  $("[data-move-text]", detail).textContent = others.length
    ? "In " + item.collection + ". Moving gives it the next number there, so its name, STL filename and SKUs change."
    : "Create another collection to move this design.";
  button.onclick = () => openMove(item);
}

function openMove(item) {
  moving = item;
  moveForm.reset();
  message(moveForm);
  busy(moveForm, false);
  const select = moveForm.elements.collection_id;
  addItemOptions(select, "Choose a sub-collection", item.collection_id);
  updateMovePreview();
  moveDialog.showModal();
  select.focus();
}

function moveSku(code, number, kind) {
  return code + "-" + String(number).padStart(3, "0") + "-" + (kind === "physical" ? "P" : "D");
}

function updateMovePreview() {
  const item = moving;
  const target = collectionById(moveForm.elements.collection_id.value);
  const warning = $("[data-move-warning]", moveForm);
  $("button[type=submit]", moveForm).disabled = !target;
  warning.hidden = !target;
  if (!target) return;
  const number = target.highest_number + 1;
  const name = target.name + " " + number;
  $("[data-move-summary]", moveForm).replaceChildren(
    element("strong", item.name), " → ", element("strong", name),
    ". The STL becomes " + name + ".stl.",
  );
  const listings = [{ kind: item.kind, sku: item.sku, etsy: item.etsy_url }];
  if (item.counterpart) listings.push({ kind: item.counterpart.kind, sku: item.counterpart.sku, etsy: item.counterpart.etsy_url });
  listings.sort((a, b) => (a.kind === "physical" ? -1 : 1));
  $("[data-sku-changes]", moveForm).replaceChildren(...listings.map((listing) => {
    const row = element("li");
    row.append(element("strong", listingNames[listing.kind] + ": "),
      (listing.sku || "no SKU") + " → " + moveSku(target.code, number, listing.kind));
    if (listing.etsy) {
      const note = element("span", "Has an Etsy listing: change its SKU on Etsy too.");
      note.className = "move-etsy-note";
      row.append(note);
    }
    return row;
  }));
  $("[data-move-advice]", moveForm).textContent = "The SKU changes. Update it on Etsy and on your site; "
    + "the old SKU is kept as an alias, so searching for it still finds this design. Number "
    + item.number + " won't be used again in " + item.collection + ".";
}

moveForm.elements.collection_id.onchange = updateMovePreview;
moveForm.onsubmit = async (event) => {
  event.preventDefault();
  busy(moveForm, true);
  try {
    const result = await api(listingApi(moving.id) + "/move", { collection_id: Number(moveForm.elements.collection_id.value) });
    busy(moveForm, false);
    moveDialog.close();
    toast("Moved to " + result.collection + ": it's now " + result.name + ". Update the SKU on Etsy and your site.");
    await refreshCollections();
    render();
  } catch (error) {
    busy(moveForm, false);
    message(moveForm, error.message, true);
    await refreshCollections();
    updateMovePreview();
  }
};

let pendingDelete;

function confirmDelete(request) {
  const form = $("#confirm-form");
  pendingDelete = request;
  $("#confirm-title").textContent = request.title;
  $("[data-confirm-text]", form).textContent = request.text;
  $(".confirm-list", form).replaceChildren(...request.items.map((name) => element("li", name)));
  message(form);
  busy(form, false);
  $("#confirm-dialog").showModal();
  $("[data-close]", form).focus();
}

$("#confirm-form").onsubmit = async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const request = pendingDelete;
  busy(form, true);
  try {
    const result = await api(request.path, {}, "DELETE");
    busy(form, false);
    $("#confirm-dialog").close();
    toast(result.warning || request.done);
    if (request.collection) {
      if (selectedCollection === String(request.collection)) selectedCollection = "";
      await refreshCollections();
      go();
    } else if (request.next !== undefined) {
      go(request.next);
    } else {
      render();
    }
    if (request.next !== undefined) await refreshCollections();  // a listing or design left: kind counts changed
  } catch (error) {
    busy(form, false);
    message(form, error.message, true);
  }
};

function fillParts(detail, item) {
  const box = $(".parts", detail);
  box.hidden = !item.parts.length;
  $(".part-list", box).replaceChildren(...item.parts.map((part) => {
    const line = element("li");
    line.append(element("span", part.name));
    const actions = element("div");
    actions.className = "actions";
    const main = element("button", "Make main");
    main.type = "button";
    main.title = "Use this STL as the item's main model; " + item.model.name + " becomes a part";
    main.onclick = async () => {
      main.disabled = true;
      try {
        await api(listingApi(item.id) + "/main-model", { file_id: part.id }, "PUT");
        toast(part.original_name + " is now the main STL.");
        render();
      } catch (error) {
        toast(error.message);
        main.disabled = false;
      }
    };
    const slicer = element("button", "Open in slicer");
    slicer.type = "button";
    slicer.onclick = () => fileAction(part, "slicer");
    const reveal = element("button", "Reveal");
    reveal.type = "button";
    reveal.onclick = () => fileAction(part, "reveal");
    const remove = element("button", "Delete");
    remove.type = "button";
    remove.className = "danger";
    remove.onclick = () => confirmDelete({
      title: "Delete STL part?",
      text: "This part leaves the Library and goes to the macOS Trash. The main STL stays.",
      items: [part.name],
      path: "/api/files/" + part.id,
      done: "Deleted " + part.name + ". It is in the Trash.",
    });
    actions.append(main, slicer, reveal, remove);
    line.append(actions);
    return line;
  }));
}

function fillInfo(detail, item) {
  const form = $(".info-form", detail);
  form.elements.info.value = item.info || "";
  form.onsubmit = async (event) => {
    event.preventDefault();
    const button = $("button[type=submit]", form);
    button.disabled = true;
    try {
      await api(listingApi(item.id) + "/info", { info: form.elements.info.value }, "PUT");
      toast("Saved notes.");
      render();
    } catch (error) {
      toast(error.message);
      button.disabled = false;
    }
  };
}

function bindDetailTabs(detail, initialTab, showPreview) {
  const tabs = $$("[role=tab]", detail);
  const panels = $$("[role=tabpanel]", detail);
  let previewStarted = false;
  function select(tab) {
    for (const button of tabs) {
      button.setAttribute("aria-selected", String(button === tab));
      button.tabIndex = button === tab ? 0 : -1;
    }
    for (const panel of panels) panel.hidden = panel.id !== tab.getAttribute("aria-controls");
    if (tab.id === "tab-overview" && !previewStarted) {
      previewStarted = true;
      showPreview();
    }
  }
  tabs.forEach((tab, index) => {
    tab.onclick = () => select(tab);
    tab.onkeydown = (event) => {
      let next;
      switch (event.key) {
        case "ArrowLeft": next = (index + tabs.length - 1) % tabs.length; break;
        case "ArrowRight": next = (index + 1) % tabs.length; break;
        case "Home": next = 0; break;
        case "End": next = tabs.length - 1; break;
        default: return;
      }
      event.preventDefault();
      select(tabs[next]);
      tabs[next].focus();
    };
  });
  select(tabs.find((tab) => tab.id === initialTab) || tabs[0]);
}

async function renderDetail(id, turn) {
  const item = await api(listingApi(id));
  if (turn !== navigation) return;
  const previous = $(".detail", view);
  const sameListing = previous?.dataset.listingId === item.id;
  const activeTab = sameListing ? $("[aria-selected=true]", previous).id : "tab-overview";
  const detail = template("detail");
  detail.dataset.listingId = item.id;
  $(".back", detail).onclick = (event) => { event.preventDefault(); go(); };
  $(".location", detail).textContent = projectNames[item.kind] + " / " + item.collection;
  paint($(".location", detail), item.collection_id);
  fillMove(detail, item);
  $("h1", detail).textContent = item.title || item.name;
  if (item.title && item.title !== item.name) {
    const name = $(".internal-name", detail);
    name.hidden = false;
    name.textContent = item.name;
  }
  const other = item.kind === "physical" ? "digital" : "physical";
  const counterpart = $(".counterpart", detail);
  counterpart.textContent = (item.counterpart ? "Go to " : "Create ") + other + " version";
  counterpart.onclick = async () => {
    counterpart.disabled = true;
    try {
      const result = item.counterpart || await api(listingApi(id) + "/counterpart", {});
      go(result.id);
    } catch (error) {
      toast(error.message);
      counterpart.disabled = false;
    }
  };
  for (const name of $$(".model-file", detail)) name.textContent = item.model.name;
  if (item.model.name !== item.model.original_name) {
    const source = $(".source-file", detail);
    source.textContent = "Original filename: " + item.model.original_name;
    source.hidden = false;
  }
  for (const button of $$("[data-slicer]", detail)) button.onclick = () => fileAction(item.model, "slicer");
  $("[data-reveal]", detail).onclick = () => fileAction(item.model, "reveal");
  $("[data-replace]", detail).onclick = () => openReplace(item);
  fillParts(detail, item);
  fillInfo(detail, item);
  const reviewSource = $("[data-review-source]", detail);
  reviewSource.hidden = !item.has_review_source;
  reviewSource.onclick = () => api(listingApi(id) + "/review-source", {}).catch((error) => toast(error.message));

  $("[data-title-source]", detail).textContent = item.title
    ? "This link supplies the product title."
    : item.etsy_url ? "Paste the full Etsy listing URL to set the product title." : "Save the Etsy link to set the product title.";
  const copySku = $("[data-copy-sku]", detail);
  copySku.hidden = !item.sku;
  copySku.onclick = async () => {
    try {
      await navigator.clipboard.writeText(item.sku);
      toast("Copied " + item.sku + ".");
    } catch {
      toast("Copying was blocked. The SKU is " + item.sku + ".");
    }
  };
  const identity = $(".identity-form", detail);
  identity.elements.aliases.value = item.aliases;
  identity.elements.sku.value = item.sku;
  identity.onsubmit = async (event) => {
    event.preventDefault();
    const sku = identity.elements.sku.value.trim();
    const values = { aliases: identity.elements.aliases.value, sku };
    const button = $("button[type=submit]", identity);
    button.disabled = true;
    try {
      await api(listingApi(id) + "/identity", values, "PUT");
      toast(sku !== item.sku
        ? "SKU is now " + sku + "." + (item.etsy_url ? " Change it on Etsy too." : "")
        : "Saved details.");
      render();
    } catch (error) {
      toast(error.message);
      button.disabled = false;
    }
  };
  fillTasks(detail, item);
  fillSales(detail, item);
  fillDanger(detail, item);
  fillPhotos(detail, item);
  const events = $(".activity ol", detail);
  for (const event of item.activity) {
    const line = element("li", event.message);
    const date = new Date(event.happened_at.replace(" ", "T") + "Z");
    const time = element("time", date.toLocaleString());
    time.dateTime = date.toISOString();
    line.append(time);
    events.append(line);
  }
  view.replaceChildren(detail);
  bindDetailTabs(detail, activeTab, () => {
    const cover = item.kind === "physical" && item.photos.find((photo) => photo.id === item.cover_id);
    if (cover) showCover(detail, item, cover, turn);
    else showModel(detail, item, turn);
  });
}

const reviewHandoffs = {
  forma: [
    "Create one folder per design, for example Willow planter.",
    "Include the Forma source or generator, its inputs and dependencies, and an STL export in millimetres. Use main.stl for the primary model when there are several STLs.",
    "Include any useful 3MF and preview, plus a README with dimensions and the command or steps to rebuild it. Keep dependencies in their relative folders.",
  ],
  etsy: [
    "Create one folder per design, for example Spiral bud vase.",
    "Include the print-ready STL and any separately printable parts. Use main.stl for the primary model when there are several STLs.",
    "Include finished listing images and a README with dimensions in millimetres, print settings, and any assembly notes.",
  ],
};

function reviewFileUrl(entry, file, preview = false) {
  const query = new URLSearchParams({ name: entry.name, file });
  if (preview) {
    query.set("preview", "true");
    query.set("v", entry.version);
  }
  return "/api/review/file?" + query;
}

function openReviewFinder(entry) {
  const query = entry ? "?" + new URLSearchParams({ name: entry.name }) : "";
  return api("/api/review/finder" + query, {}).catch((error) => toast(error.message));
}

async function copyReviewText(text, success) {
  try {
    await navigator.clipboard.writeText(text);
    toast(success);
  } catch {
    // Keep the full text selectable if clipboard access is unavailable.
    const dialog = $("#review-copy-dialog");
    const field = $("textarea", dialog);
    field.value = text;
    dialog.showModal();
    field.select();
  }
}

function revisionPrompt(entries, notes, inbox) {
  const designs = entries.map((entry) => [
    "- " + entry.name,
    "  Review link: " + location.origin + "/" + reviewLink(entry.name),
    "  Local path: " + JSON.stringify(entry.path),
    ...(entry.folder && entry.main ? ["  Main STL: " + JSON.stringify(entry.main)] : []),
  ].join("\n"));
  return [
    "Revise the selected Propagenza designs.",
    "", "Requested changes:", notes || "[Describe what to fix for each selected design.]",
    "", "Designs:", ...designs,
    "", "Keep the submitted files intact. Save each revised design in a new, versioned folder under " + JSON.stringify(inbox) + ". Include updated source files and STL exports where applicable.",
    "Report what changed and which checks you ran.",
  ].join("\n");
}

function reviewRow(entry, onSelect) {
  const row = element("li");
  const check = element("input");
  check.type = "checkbox";
  check.setAttribute("aria-label", "Select " + entry.name);
  check.onchange = () => onSelect(entry.name, check.checked);
  const preview = element("div");
  preview.className = "review-preview";
  const img = element("img");
  img.alt = "";
  img.hidden = true;
  preview.append(img, element("span", entry.main ? "STL" : entry.folder ? "Folder" : "File"));
  const photo = entry.files.find((file) => PHOTO_TYPES.includes(extension(file)));
  if (photo || entry.main) {
    attachPreview(preview, photo && reviewFileUrl(entry, photo, true),
      entry.main && reviewFileUrl(entry, entry.main, true), modelColor());
  }

  const text = element("div");
  const details = element("details");
  const summary = element("summary", entry.name);
  details.append(summary);
  const files = element("ul");
  for (const file of entry.files) {
    const item = element("li");
    const link = element("a", file);
    link.href = reviewFileUrl(entry, file);
    item.append(link);
    files.append(item);
  }
  details.append(files);
  const count = entry.files.length;
  const meta = element("p", count + (count === 1 ? " file" : " files") +
    (entry.unsupported ? " · Replace links or special files before moving" :
      entry.main ? " · Main STL: " + entry.main : " · Add an STL to move to a collection"));
  text.append(details, meta);
  const finder = element("button", "Reveal in Finder");
  finder.type = "button";
  finder.onclick = () => openReviewFinder(entry);
  row.append(check, preview, text, finder);
  return row;
}

function openReviewMove(entries, onFinished) {
  const dialog = $("#review-move-dialog");
  const form = $("form", dialog);
  form.reset();
  addItemOptions(form.elements.collection, "Choose a sub-collection");
  $("[data-review-move-summary]", form).textContent = entries.length === 1
    ? "Move " + entries[0].name + " into the Library."
    : "Move all " + entries.length + " selected designs into the same sub-collection.";
  const missingDestination = form.elements.collection.options.length === 1;
  message(form, missingDestination ? "Add a sub-collection in the Library first." : "", missingDestination);
  $("button[type=submit]", form).disabled = missingDestination;
  form.onsubmit = async (event) => {
    event.preventDefault();
    const collectionId = Number(form.elements.collection.value);
    const kind = form.elements.kind.value;
    busy(form, true);
    const results = [];
    for (const [index, entry] of entries.entries()) {
      message(form, "Moving " + (index + 1) + " of " + entries.length + "…");
      try {
        const saved = await api("/api/review/move", {
          name: entry.name, version: entry.version, collection_id: collectionId, kind,
        });
        results.push({ entry, saved });
      } catch (error) {
        results.push({ entry, error: error.message });
      }
    }
    busy(form, false);
    dialog.close();
    onFinished(results);
  };
  dialog.showModal();
}

async function renderReview(turn) {
  const initial = await api("/api/review");
  if (turn !== navigation) return;
  const section = template("review");
  const list = $("[data-review-list]", section);
  const empty = $("[data-review-empty]", section);
  const selectAll = $("[data-review-all]", section);
  const counter = $("[data-review-count]", section);
  const selection = $("[data-review-selection]", section);
  const notes = $("[data-review-notes]", section);
  const copy = $("[data-review-copy]", section);
  const move = $("[data-review-move]", section);
  const refresh = $("[data-review-refresh]", section);
  const status = $("[data-review-results]", section);
  const selected = new Set();
  let entries = [];
  const picked = () => entries.filter((entry) => selected.has(entry.name));

  function updateSelection() {
    const chosen = picked();
    counter.textContent = chosen.length + " selected";
    selectAll.checked = chosen.length > 0 && chosen.length === entries.length;
    selectAll.indeterminate = chosen.length > 0 && !selectAll.checked;
    copy.disabled = !chosen.length;
    move.disabled = !chosen.length || chosen.some((entry) => !entry.main || entry.unsupported);
  }

  function fillQueue(next) {
    entries = next;
    for (const name of selected) {
      if (!entries.some((entry) => entry.name === name)) selected.delete(name);
    }
    list.replaceChildren(...entries.map((entry) => {
      const row = reviewRow(entry, (name, checked) => {
        if (checked) selected.add(name);
        else selected.delete(name);
        updateSelection();
      });
      $("input", row).checked = selected.has(entry.name);
      if (location.hash === reviewLink(entry.name)) {
        $("details", row).open = true;
        row.classList.add("review-target");
      }
      return row;
    }));
    selection.hidden = !entries.length;
    empty.hidden = Boolean(entries.length);
    updateSelection();
  }

  async function refreshQueue() {
    refresh.disabled = true;
    try {
      fillQueue((await api("/api/review")).entries);
    } catch (error) {
      toast(error.message);
    } finally {
      refresh.disabled = false;
    }
  }

  $("[data-review-path]", section).textContent = initial.path;
  $("[data-review-finder]", section).onclick = () => openReviewFinder();
  $("[data-review-copy-path]", section).onclick = () => copyReviewText(initial.path, "Copied the Review folder path.");
  for (const button of $$("[data-handoff]", section)) {
    button.onclick = () => copyReviewText(
      [...reviewHandoffs[button.dataset.handoff], "", "Drop the complete folder here for review:", initial.path].join("\n"),
      "Copied the submission instructions.",
    );
  }

  refresh.onclick = refreshQueue;
  selectAll.onchange = () => {
    selected.clear();
    if (selectAll.checked) for (const entry of entries) selected.add(entry.name);
    for (const check of $$("input", list)) check.checked = selectAll.checked;
    updateSelection();
  };
  copy.onclick = () => copyReviewText(revisionPrompt(picked(), notes.value.trim(), initial.path), "Copied the revision prompt.");
  move.onclick = () => openReviewMove(picked(), async (results) => {
    const lines = results.map(({ entry, saved, error }) => {
      const line = element("p");
      if (saved) {
        selected.delete(entry.name);
        const link = element("a", saved.name);
        link.href = listingLink(saved.id);
        line.append(entry.name + " moved to ", link, ".");
      } else {
        line.textContent = entry.name + " · " + error;
        line.className = "review-error";
      }
      return line;
    });
    status.replaceChildren(...lines);
    status.hidden = false;
    await refreshQueue();
    await refreshCollections().catch((error) => toast(error.message));
  });

  fillQueue(initial.entries);
  view.replaceChildren(section);
  $(".review-target", list)?.scrollIntoView({ block: "nearest" });
}

async function render() {
  const turn = ++navigation;
  viewer?.dispose();
  viewer = undefined;
  renderNavigation();
  const id = location.hash.startsWith("#item/") ? location.hash.slice(6) : "";
  try {
    if (inReview()) await renderReview(turn);
    else if (id) await renderDetail(encodeURIComponent(id), turn);
    else await renderLibrary(turn);
  } catch (error) {
    if (turn === navigation) view.replaceChildren(element("p", error.message));
  }
}

function addOptions(select, placeholder, rootsOnly = false, excludedId = null) {
  const first = element("option", placeholder);
  first.value = "";
  select.replaceChildren(first);
  function add(items, indent = "") {
    for (const collection of items) {
      if (collection.id !== excludedId) {
        const option = element("option", indent + collection.name);
        option.value = String(collection.id);
        select.append(option);
      }
      if (!rootsOnly) add(branch(collection.id), "↳ ");
    }
  }
  add(branch());
}

// Items live only in sub-collections, so import and move offer those, grouped under their top-level collection.
function addItemOptions(select, placeholder, excludedId = null) {
  const first = element("option", placeholder);
  first.value = "";
  select.replaceChildren(first);
  for (const top of branch()) {
    const subs = branch(top.id).filter((collection) => collection.id !== excludedId);
    if (!subs.length) continue;
    const group = document.createElement("optgroup");
    group.label = top.name;
    for (const collection of subs) {
      const option = element("option", collection.name);
      option.value = String(collection.id);
      group.append(option);
    }
    select.append(group);
  }
}

function prepareAssetChoices(preferred) {
  addItemOptions(assetCollection, "Choose a sub-collection");
  const chosen = collectionById(preferred);
  assetCollection.value = chosen?.parent_id ? String(chosen.id) : "";
}

function updateAssetReview() {
  const collection = collections.find((item) => String(item.id) === assetCollection.value);
  const review = $(".filename-review", assetForm);
  $("[data-original]", review).textContent = modelFile?.name || "";
  $("[data-proposed]", review).textContent = collection?.next_filename || "Choose a sub-collection";
  review.hidden = !modelFile;
  $("button[type=submit]", assetForm).disabled = !modelFile || !collection;
}

function openAsset() {
  assetForm.reset();
  modelFile = undefined;
  folder = undefined;
  renderFolder();
  importKey = crypto.randomUUID();
  message(assetForm);
  prepareAssetChoices(selectedCollection);
  updateAssetReview();
  assetDialog.showModal();
}

function dropTarget(label, receive, receiveFolder) {
  label.addEventListener("dragover", (event) => {
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    label.classList.add("is-over");
  });
  label.addEventListener("dragleave", () => label.classList.remove("is-over"));
  label.addEventListener("drop", (event) => {
    event.preventDefault();
    label.classList.remove("is-over");
    if (label.closest("form").dataset.busy === "true") return;
    const files = [...event.dataTransfer.files];
    if (!receiveFolder) return receive(files);
    // Entries must be read during the drop event; the folder is then walked asynchronously.
    receiveFolder(event.dataTransfer.items)
      .then((handled) => { if (!handled) receive(files); })
      .catch(() => message(label.closest("form"), "This folder could not be read. Use Choose folder instead.", true));
  });
}

function acceptModel(files) {
  if (files.length !== 1 || !files[0].name.toLowerCase().endsWith(".stl")) {
    message(assetForm, "Choose one STL file, or drop a whole folder.", true);
    return;
  }
  modelFile = files[0];
  folder = undefined;
  renderFolder();
  importKey = crypto.randomUUID();
  message(assetForm);
  updateAssetReview();
}

const PHOTO_TYPES = [".avif", ".bmp", ".dng", ".gif", ".heic", ".heif", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"];
const TEXT_TYPES = [".md", ".markdown", ".txt"];
const MAX_INFO = 100000;
const extension = (name) => (name.includes(".") ? name.slice(name.lastIndexOf(".")).toLowerCase() : "");
const byPath = (a, b) => a.path.localeCompare(b.path, undefined, { numeric: true, sensitivity: "base" });

// entries: [{ file, path }] with the path relative to the chosen folder.
function acceptFolder(name, entries) {
  const visible = entries.filter(({ path }) => !path.split("/").some((part) => part.startsWith(".")));
  const groups = { stl: [], photos: [], texts: [], skipped: [] };
  for (const entry of visible.sort(byPath)) {
    const type = extension(entry.file.name);
    const group = type === ".stl" ? "stl" : PHOTO_TYPES.includes(type) ? "photos" : TEXT_TYPES.includes(type) ? "texts" : "skipped";
    groups[group].push({ ...entry, status: "" });
  }
  if (!groups.stl.length) {
    message(assetForm, "This folder has no STL file. Choose a folder with at least one STL.", true);
    return;
  }
  const [main, ...parts] = groups.stl;
  folder = { name, main, parts, photos: groups.photos, texts: groups.texts, skipped: groups.skipped,
             listingId: null, infoSaved: false };
  modelFile = main.file;
  importKey = crypto.randomUUID();
  message(assetForm);
  renderFolder();
  updateAssetReview();
}

function folderLine(label, entries, note) {
  const line = element("li");
  line.append(element("strong", label + ": "));
  line.append(entries.map((entry) => entry.path + (entry.status ? " (" + entry.status + ")" : "")).join(", ") || "none");
  if (note) line.append(element("span", " · " + note));
  if (entries.some((entry) => entry.failed)) line.classList.add("error");
  else if (entries.length && entries.every((entry) => entry.status)) line.classList.add("done");
  return line;
}

function renderFolder() {
  const summary = $(".folder-summary", assetForm);
  summary.hidden = !folder;
  if (!folder) return;
  $(".folder-name", summary).textContent = "Folder: " + folder.name;
  const lines = [
    folderLine("Main STL", [folder.main], "you can choose another on the item later"),
    folderLine("Other STL parts", folder.parts),
    folderLine("Finished photos", folder.photos, folder.photos.length ? "the first becomes the cover" : ""),
    folderLine("Info from", folder.texts),
  ];
  if (folder.skipped.length) lines.push(folderLine("Skipped", folder.skipped, "these file types aren't kept in the Library"));
  $(".folder-groups", summary).replaceChildren(...lines);
}

// Dropped folders arrive as entries; read every level, draining each directory reader until it's empty.
async function readDropped(items) {
  const roots = [...items].map((item) => item.webkitGetAsEntry?.()).filter(Boolean);
  const directory = roots.length === 1 && roots[0].isDirectory ? roots[0] : null;
  if (!directory) return null;
  const entries = [];
  async function walk(entry, prefix) {
    if (entry.isFile) {
      const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
      entries.push({ file, path: prefix + entry.name });
      return;
    }
    const reader = entry.createReader();
    for (;;) {
      const batch = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
      if (!batch.length) break;
      for (const child of batch) await walk(child, entry === directory ? "" : prefix + entry.name + "/");
    }
  }
  await walk(directory, "");
  return { name: directory.name, entries };
}

async function saveFolderExtras(listingId) {
  const item = await api(listingApi(listingId));
  const steps = [
    ...folder.parts.map((entry) => ({ entry, kind: "part" })),
    ...folder.photos.map((entry) => ({ entry, kind: "photo" })),
  ].filter(({ entry }) => !entry.done);
  for (const [index, { entry, kind }] of steps.entries()) {
    message(assetForm, "Saving " + entry.path + " (" + (index + 1) + " of " + steps.length + ")…");
    const body = new FormData();
    body.set("file", entry.file);
    try {
      let result;
      if (kind === "part") {
        result = await api(listingApi(listingId) + "/parts", body);
      } else {
        body.set("role", "ready");
        body.set("name", photoName(item, entry.file));
        result = await api(listingApi(listingId) + "/photos", body);
      }
      entry.status = result.status === "saved" ? "saved" : "already there";
      entry.done = true;
      entry.failed = false;
    } catch (error) {
      entry.status = "failed: " + error.message;
      entry.failed = true;
    }
    renderFolder();
  }
  if (folder.texts.length && !folder.infoSaved) {
    message(assetForm, "Reading the info…");
    try {
      const parts = [];
      for (const entry of folder.texts) {
        parts.push((folder.texts.length > 1 ? "## " + entry.path + "\n\n" : "") + (await entry.file.text()).trim());
      }
      const info = parts.join("\n\n");
      if (info.length > MAX_INFO) throw new Error("The text files are longer than 100,000 characters. Paste the part you need into Info.");
      await api(listingApi(listingId) + "/info", { info }, "PUT");
      folder.infoSaved = true;
      for (const entry of folder.texts) { entry.status = "saved"; entry.failed = false; }
    } catch (error) {
      for (const entry of folder.texts) { entry.status = "failed: " + error.message; entry.failed = true; }
    }
    renderFolder();
  }
  return [...folder.parts, ...folder.photos, ...folder.texts].filter((entry) => entry.failed).length;
}

function updateReplaceReview() {
  const { item, file } = replacement;
  const review = $(".filename-review", modelForm);
  $("[data-original]", review).textContent = file?.name || "";
  $("[data-proposed]", review).textContent = item.model.name;
  review.hidden = !file;
  $("[data-replace-note]", modelForm).textContent =
    item.name + " keeps its name and number. The current " + item.model.name + " moves to the Trash.";
  $("button[type=submit]", modelForm).disabled = !file;
}

function openReplace(item) {
  modelForm.reset();
  replacement = { item, file: undefined };
  message(modelForm);
  updateReplaceReview();
  modelDialog.showModal();
}

function acceptReplacement(files) {
  if (files.length !== 1 || !files[0].name.toLowerCase().endsWith(".stl")) {
    message(modelForm, "Choose one STL file.", true);
    return;
  }
  replacement.file = files[0];
  message(modelForm);
  updateReplaceReview();
}

modelForm.onsubmit = async (event) => {
  event.preventDefault();
  const { item, file } = replacement;
  if (!file) return;
  busy(modelForm, true);
  message(modelForm, "Saving the new STL…");
  const body = new FormData();
  body.set("file", file);
  try {
    const result = await api(listingApi(item.id) + "/model", body);
    busy(modelForm, false);
    modelDialog.close();
    if (result.status === "unchanged") toast("This file is already the current STL. Nothing changed.");
    else toast(result.warning || "Replaced " + item.model.name + ". If it is open in your slicer, open it again there.");
    render();
  } catch (error) {
    busy(modelForm, false);
    updateReplaceReview();
    message(modelForm, error.message, true);
  }
};

function openCollection(fromAsset = false) {
  collectionForm.reset();
  message(collectionForm);
  const parent = collectionForm.elements.parent_id;
  addOptions(parent, fromAsset ? "Choose a top-level collection" : "Top-level collection", true);
  // Items go in sub-collections, so one made for an import needs a parent.
  parent.required = fromAsset;
  const selected = collections.find((item) => String(item.id) === selectedCollection);
  parent.value = selected ? String(selected.parent_id || selected.id) : "";
  parent.onchange = () => fillSwatches(collectionForm, chosenColor(collectionForm), parent.value);
  fillSwatches(collectionForm, "", parent.value);
  collectionForm.dataset.fromAsset = String(fromAsset);
  collectionDialog.showModal();
}

const editForm = $("#edit-collection-form");
const attributeList = $("[data-attributes]", editForm);
const addAttribute = $("[data-add-attribute]", editForm);
let editing;

function attributeRow({ id = "", name = "", type = "" } = {}) {
  const row = template("attribute");
  row.dataset.attributeId = id;
  $("[data-attribute-name]", row).value = name;
  $("[data-attribute-type]", row).value = type;
  $(".remove-option", row).onclick = () => {
    row.remove();
    addAttribute.focus();
  };
  return row;
}

addAttribute.onclick = () => {
  const row = attributeRow();
  attributeList.append(row);
  $("[data-attribute-name]", row).focus();
};

function openEditCollection(collection) {
  editing = collection;
  editForm.reset();
  message(editForm);
  const name = editForm.elements.name;
  name.value = collection.name;
  name.readOnly = collection.designs > 0;
  $("[data-name-hint]", editForm).hidden = !collection.designs;
  const parent = editForm.elements.parent_id;
  addOptions(parent, "Top-level collection", true);
  for (const option of parent.options) option.hidden = option.value === String(collection.id);
  parent.options[0].disabled = collection.designs > 0 && Boolean(collection.parent_id);
  parent.value = collection.parent_id ? String(collection.parent_id) : "";
  parent.onchange = () => fillSwatches(editForm, chosenColor(editForm), parent.value);
  fillSwatches(editForm, collection.color, parent.value);
  attributeList.replaceChildren(...collection.attributes.map((attribute) => attributeRow(attribute)));
  editLocks();
  $("#edit-collection-dialog").showModal();
}

function editLocks() {
  const collection = editing;
  busy(editForm, false);
  editForm.elements.parent_id.disabled = collection.children > 0;
  const parentHint = $("[data-parent-hint]", editForm);
  parentHint.textContent = collection.children
    ? "It has sub-collections, so it stays at the top level."
    : "It holds items, so it stays inside a top-level collection.";
  parentHint.hidden = !collection.children && !(collection.designs && collection.parent_id);
  $("[data-code-hint]", editForm).textContent = collection.code
    ? "SKU code " + collection.code + (collection.highest_number
      ? ". It stays the same when you rename or move the collection."
      : ". It follows the names until the first item is added, then stays the same.") : "";
  const remove = $("[data-delete-collection]", editForm);
  const blockers = [];
  if (collection.designs) blockers.push(collection.designs + (collection.designs === 1 ? " design" : " designs"));
  if (collection.children) blockers.push(collection.children + (collection.children === 1 ? " sub-collection" : " sub-collections"));
  remove.disabled = blockers.length > 0;
  const hint = $("[data-delete-hint]", editForm);
  hint.hidden = !blockers.length;
  hint.textContent = "Only an empty collection can be deleted. This one has " + blockers.join(" and ") + ".";
}

editForm.onsubmit = async (event) => {
  event.preventDefault();
  const parent = editForm.elements.parent_id.value;
  const body = {
    name: editForm.elements.name.value,
    parent_id: parent ? Number(parent) : null,
    color: chosenColor(editForm),
    attributes: $$(".attribute-row", attributeList).map((row) => ({
      id: row.dataset.attributeId || null,
      name: $("[data-attribute-name]", row).value,
      type: $("[data-attribute-type]", row).value,
    })),
  };
  busy(editForm, true);
  message(editForm);
  try {
    await api("/api/collections/" + editing.id, body, "PUT");
    editLocks();
    $("#edit-collection-dialog").close();
    toast("Saved the collection.");
    await refreshCollections();
    render();
  } catch (error) {
    editLocks();
    message(editForm, error.message, true);
  }
};

$("[data-delete-collection]", editForm).onclick = () => {
  $("#edit-collection-dialog").close();
  confirmDelete({
    title: "Delete " + editing.name + "?",
    text: "The collection is empty, so nothing else is removed and no files go to the Trash.",
    items: [],
    path: "/api/collections/" + editing.id,
    done: "Deleted the collection " + editing.name + ".",
    collection: editing.id,
  });
};

collectionForm.onsubmit = async (event) => {
  event.preventDefault();
  const { name, parent_id } = Object.fromEntries(new FormData(collectionForm));
  busy(collectionForm, true);
  try {
    const collection = await api("/api/collections", {
      name, parent_id: parent_id ? Number(parent_id) : null, color: chosenColor(collectionForm),
    });
    await refreshCollections();
    collectionDialog.close();
    if (collectionForm.dataset.fromAsset === "true") {
      prepareAssetChoices(String(collection.id));
      importKey = crypto.randomUUID();
      updateAssetReview();
    } else {
      selectedCollection = String(collection.id);
      search.value = "";
      go();
    }
  } catch (error) {
    message(collectionForm, error.message, true);
  } finally {
    busy(collectionForm, false);
  }
};

assetForm.onsubmit = async (event) => {
  event.preventDefault();
  const collection = collections.find((item) => String(item.id) === assetCollection.value);
  if (!modelFile || !collection) return;
  const values = new FormData();
  values.set("collection_id", String(collection.id));
  values.set("kind", new FormData(assetForm).get("kind"));
  values.set("import_key", importKey);
  values.set("expected_number", String(folder?.expectedNumber ?? collection.highest_number + 1));
  if (folder) folder.expectedNumber ??= collection.highest_number + 1;
  values.set("file", modelFile);
  busy(assetForm, true);
  message(assetForm, "Copying and verifying the STL…");
  try {
    // A retry after a failed folder step reuses the same import key, so the design isn't created twice.
    const listing = await api("/api/import", values);
    if (folder) {
      folder.listingId = listing.id;
      folder.main.status = "saved";
      renderFolder();
      const failed = await saveFolderExtras(listing.id);
      await refreshCollections();
      if (failed) {
        message(assetForm, failed + " file" + (failed > 1 ? "s" : "") + " failed. The item is saved; choose Save asset to retry them.", true);
        return;
      }
    }
    assetDialog.close();
    go(listing.id);
    toast(folder ? "Saved the folder: the STL, its parts, photos and info." : "Saved the asset and its local STL copy.");
    await refreshCollections();
  } catch (error) {
    if (error.status === 409) {
      try {
        await refreshCollections();
      } catch {
        // Leave the original error visible if the connection is unavailable.
      }
    }
    message(assetForm, error.message, true);
  } finally {
    busy(assetForm, false);
    updateAssetReview();
  }
};

function photoName(item, file) {
  const prefix = item.name.toLowerCase().replaceAll(/[^a-z0-9]+/g, "-").replaceAll(/^-|-$/g, "");
  return (prefix ? prefix + "-" : "") + file.name;
}

function openPhotos(item, role) {
  photoForm.reset();
  message(photoForm);
  photoBatch = { item, role, files: [] };
  $("#photo-dialog-title").textContent = role === "raw" ? "Add raw photos" : "Add finished photos";
  updatePhotoQueue();
  photoDialog.showModal();
}

function updatePhotoQueue() {
  const list = $(".photo-queue", photoForm);
  list.replaceChildren();
  for (const entry of photoBatch.files) {
    const line = element("li");
    const label = element("label", entry.file.name);
    const input = element("input");
    input.value = entry.name;
    input.setAttribute("aria-label", "Library filename for " + entry.file.name);
    input.disabled = entry.done;
    input.oninput = () => { entry.name = input.value; };
    label.append(input);
    line.append(label);
    if (entry.result) {
      const status = element("p", entry.result);
      status.classList.toggle("error", entry.failed);
      line.append(status);
    }
    list.append(line);
  }
  $("button[type=submit]", photoForm).disabled = !photoBatch.files.some((entry) => !entry.done);
}

function acceptPhotos(files) {
  const emptyQueue = photoBatch.files.every((entry) => entry.done);
  if (emptyQueue) photoBatch.files = [];
  for (const file of files) {
    photoBatch.files.push({ file, name: photoName(photoBatch.item, file), result: "", done: false, failed: false });
  }
  updatePhotoQueue();
  message(photoForm);
}

photoForm.onsubmit = async (event) => {
  event.preventDefault();
  const { files, item, role } = photoBatch;
  const queue = files.filter((entry) => !entry.done);
  busy(photoForm, true);
  for (const [index, entry] of queue.entries()) {
    message(photoForm, "Saving photo " + (index + 1) + " of " + queue.length + "…");
    const body = new FormData();
    body.set("role", role);
    body.set("file", entry.file);
    body.set("name", entry.name);
    try {
      const result = await api(listingApi(item.id) + "/photos", body);
      const matches = (result.matches || []).map((match) => match.title + " / " + match.role);
      entry.result = (result.status === "saved" ? "Saved as " : "Already present as ") + result.file.name;
      if (matches.length) entry.result += ". Same content in " + matches.join(", ") + ".";
      entry.done = true;
      entry.failed = false;
    } catch (error) {
      entry.result = "Failed: " + error.message;
      entry.failed = true;
    }
  }
  busy(photoForm, false);
  updatePhotoQueue();
  const failed = queue.filter((entry) => entry.failed).length;
  message(photoForm, failed ? failed + " failed. Review the results and retry." : "Finished. Your library copies are ready.", failed > 0);
  render();
};

for (const dialog of $$("dialog")) {
  for (const button of $$("[data-close]", dialog)) button.onclick = () => dialog.close();
  dialog.addEventListener("cancel", (event) => {
    if ($("form", dialog).dataset.busy === "true") event.preventDefault();
  });
}

$("#add-asset").onclick = openAsset;
$("#add-collection").onclick = () => openCollection();
$("#asset-new-collection").onclick = () => openCollection(true);
$("#model-input").onchange = (event) => acceptModel([...event.target.files]);
$("#photo-input").onchange = (event) => {
  acceptPhotos([...event.target.files]);
  event.target.value = "";
};
dropTarget($(".drop", assetForm), acceptModel, async (items) => {
  const dropped = await readDropped(items);
  if (!dropped) return false;
  acceptFolder(dropped.name, dropped.entries);
  return true;
});
dropTarget($(".drop", photoForm), acceptPhotos);
dropTarget($(".drop", modelForm), acceptReplacement);
$("#replace-input").onchange = (event) => {
  acceptReplacement([...event.target.files]);
  event.target.value = "";
};
assetForm.onchange = (event) => {
  if (event.target.type === "file") return;
  if (folder?.listingId) {
    // The item already exists; changing the options now would start a second one.
    message(assetForm, "This folder's item is already saved. Close this window and start a new import to change the options.", true);
    return;
  }
  importKey = crypto.randomUUID();
  updateAssetReview();
};
$("#folder-input").onchange = (event) => {
  const files = [...event.target.files];
  event.target.value = "";
  if (!files.length) return;
  const name = (files[0].webkitRelativePath || files[0].name).split("/")[0];
  acceptFolder(name, files.map((file) => ({ file, path: file.webkitRelativePath.split("/").slice(1).join("/") || file.name })));
};
for (const button of $$("[data-kind]", $("#projects"))) {
  button.onclick = () => {
    selectedProject = button.dataset.kind;
    selectedCollection = "";
    search.value = "";
    go();
  };
}
$("[data-home]").onclick = (event) => {
  event.preventDefault();
  selectedProject = selectedCollection = "";
  search.value = "";
  go();
};
$("#search-form").onsubmit = (event) => { event.preventDefault(); go(); };
let searchTimer;
search.oninput = () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    selectedProject = selectedCollection = "";
    go();
  }, 140);
};
window.addEventListener("hashchange", () => {
  if (location.hash.startsWith("#item/")) window.scrollTo(0, 0);
  render();
});
refreshCollections().catch((error) => toast(error.message)).finally(render);
