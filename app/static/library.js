const $ = (selector, parent = document) => parent.querySelector(selector);
const $$ = (selector, parent = document) => [...parent.querySelectorAll(selector)];
const element = (tag, text) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
};
const template = (name) => $("#" + name + "-template").content.firstElementChild.cloneNode(true);
const contentUrl = (id) => "/api/files/" + id + "/content";
const listingApi = (id) => "/api/listings/" + id;
const listingLink = (id) => "#item/" + id;
const projectNames = { physical: "Physical objects", digital: "Digital downloads" };
const listingNames = { physical: "Physical", digital: "Digital" };

const view = $("#view");
const search = $("#search");
const assetDialog = $("#asset-dialog");
const assetForm = $("#asset-form");
const assetCollection = $("#asset-collection");
const collectionDialog = $("#collection-dialog");
const collectionForm = $("#collection-form");
const photoDialog = $("#photo-dialog");
const photoForm = $("#photo-form");

let collections = [];
let selectedCollection = "";
let selectedProject = "";
let navigation = 0;
let viewer;
let toastTimer;
let modelFile;
let importKey;
let photoBatch;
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

function renderNavigation() {
  for (const button of $$("[data-kind]", $("#projects"))) {
    button.setAttribute("aria-pressed", String(button.dataset.kind === selectedProject));
  }
  const tree = $("#collection-tree");
  tree.replaceChildren(...branch().map(collectionNode));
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
  row.append(button);
  const children = branch(collection.id);
  if (children.length) {
    const list = element("ul");
    list.append(...children.map(collectionNode));
    row.append(list);
  }
  return row;
}

async function refreshCollections() {
  collections = await api("/api/collections");
  renderNavigation();
}

function attachCatalogPreview(card, item) {
  const img = $("img", card);
  const placeholder = $(".catalog-preview span", card);
  function show(url) {
    img.addEventListener("load", () => { img.hidden = false; placeholder.hidden = true; }, { once: true });
    img.src = url;
  }
  const observer = new IntersectionObserver(async ([entry]) => {
    if (!entry.isIntersecting) return;
    observer.disconnect();
    const renderStl = async () => {
      try {
        const module = await viewerModule();
        if (img.isConnected) show(await module.thumbnail(contentUrl(item.model_id)));
      } catch {
        // Keep the STL link available on computers without WebGL.
      }
    };
    if (item.cover_id) {
      img.addEventListener("error", renderStl, { once: true });
      show(contentUrl(item.cover_id));
    } else {
      await renderStl();
    }
  }, { rootMargin: "180px" });
  observer.observe(card);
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
    const other = item.kind === "physical" ? "digital" : "physical";
    const links = { [item.kind]: item.id, [other]: item.counterpart_id };
    for (const kind of ["physical", "digital"]) {
      if (!links[kind]) continue;
      const link = element("a", listingNames[kind]);
      link.href = listingLink(links[kind]);
      $(".listing-links", card).append(link);
    }
    grid.append(card);
    attachCatalogPreview(card, item);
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
  const stage = $(".preview-stage", detail);
  stage.replaceChildren(element("p", "Loading STL…"));
  $("[data-model]", detail).hidden = true;
  try {
    const module = await viewerModule();
    const model = await module.attachViewer(stage, contentUrl(item.model.id));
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
    img.hidden = true;
    $("span", preview).hidden = false;
    preview.removeAttribute("href");
    const open = $("[data-open]", card);
    open.hidden = false;
    open.onclick = () => fileAction(photo, "open");
  });
  img.src = preview.href;
  $(".photo-name", card).textContent = photo.name;
  $("[data-copy]", card).onclick = () => copyPath(photo);
  $("[data-reveal]", card).onclick = () => fileAction(photo, "reveal");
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

function fillPhotos(section, item) {
  const gallery = $("[data-gallery]", section);
  for (const [role, name] of [["ready", "Finished photos"], ["raw", "Raw photos"]]) {
    const group = element("section");
    group.className = "gallery-group";
    group.append(element("h3", name));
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
  for (const button of $$("[data-photos]", section)) {
    button.onclick = () => openPhotos(item, button.dataset.photos);
  }
}

async function renderDetail(id, turn) {
  const item = await api(listingApi(id));
  if (turn !== navigation) return;
  const detail = template("detail");
  $(".back", detail).onclick = (event) => { event.preventDefault(); go(); };
  $(".location", detail).textContent = projectNames[item.kind] + " / " + item.collection;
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
  $(".model-file", detail).textContent = item.model.name;
  if (item.model.name !== item.model.original_name) {
    $(".source-file", detail).textContent = "Source filename: " + item.model.original_name;
  }
  $("[data-slicer]", detail).onclick = () => fileAction(item.model, "slicer");
  $("[data-reveal]", detail).onclick = () => fileAction(item.model, "reveal");

  const identity = $(".identity-form", detail);
  for (const field of ["title", "sku", "aliases"]) identity.elements[field].value = item[field];
  identity.onsubmit = async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(identity));
    const button = $("button", identity);
    button.disabled = true;
    try {
      await api(listingApi(id) + "/identity", values, "PUT");
      toast("Saved listing details.");
      render();
    } catch (error) {
      toast(error.message);
      button.disabled = false;
    }
  };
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
  const cover = item.kind === "physical" && item.photos.find((photo) => photo.id === item.cover_id);
  if (cover) showCover(detail, item, cover, turn);
  else showModel(detail, item, turn);
}

async function render() {
  const turn = ++navigation;
  viewer?.dispose();
  viewer = undefined;
  renderNavigation();
  const id = location.hash.startsWith("#item/") ? location.hash.slice(6) : "";
  try {
    if (id) await renderDetail(encodeURIComponent(id), turn);
    else await renderLibrary(turn);
  } catch (error) {
    if (turn === navigation) view.replaceChildren(element("p", error.message));
  }
}

function addOptions(select, placeholder, rootsOnly = false) {
  const first = element("option", placeholder);
  first.value = "";
  select.replaceChildren(first);
  function add(items, indent = "") {
    for (const collection of items) {
      const option = element("option", indent + collection.name);
      option.value = String(collection.id);
      select.append(option);
      if (!rootsOnly) add(branch(collection.id), "↳ ");
    }
  }
  add(branch());
}

function prepareAssetChoices(preferred) {
  addOptions(assetCollection, "Choose a collection");
  assetCollection.value = preferred || "";
}

function updateAssetReview() {
  const collection = collections.find((item) => String(item.id) === assetCollection.value);
  const review = $(".filename-review", assetForm);
  $("[data-original]", review).textContent = modelFile?.name || "";
  $("[data-proposed]", review).textContent = collection?.next_filename || "Choose a collection";
  review.hidden = !modelFile;
  $("button[type=submit]", assetForm).disabled = !modelFile || !collection;
}

function openAsset() {
  assetForm.reset();
  modelFile = undefined;
  importKey = crypto.randomUUID();
  message(assetForm);
  prepareAssetChoices(selectedCollection);
  updateAssetReview();
  assetDialog.showModal();
}

function dropTarget(label, receive) {
  label.addEventListener("dragover", (event) => {
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    label.classList.add("is-over");
  });
  label.addEventListener("dragleave", () => label.classList.remove("is-over"));
  label.addEventListener("drop", (event) => {
    event.preventDefault();
    label.classList.remove("is-over");
    if (label.closest("form").dataset.busy !== "true") receive([...event.dataTransfer.files]);
  });
}

function acceptModel(files) {
  if (files.length !== 1 || !files[0].name.toLowerCase().endsWith(".stl")) {
    message(assetForm, "Choose one STL file.", true);
    return;
  }
  modelFile = files[0];
  importKey = crypto.randomUUID();
  message(assetForm);
  updateAssetReview();
}

function openCollection(fromAsset = false) {
  collectionForm.reset();
  message(collectionForm);
  const parent = collectionForm.elements.parent_id;
  addOptions(parent, "Top-level collection", true);
  const selected = collections.find((item) => String(item.id) === selectedCollection);
  parent.value = selected ? String(selected.parent_id || selected.id) : "";
  collectionForm.dataset.fromAsset = String(fromAsset);
  collectionDialog.showModal();
}

collectionForm.onsubmit = async (event) => {
  event.preventDefault();
  const { name, parent_id } = Object.fromEntries(new FormData(collectionForm));
  busy(collectionForm, true);
  try {
    const collection = await api("/api/collections", { name, parent_id: parent_id ? Number(parent_id) : null });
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
  values.set("expected_number", String(collection.highest_number + 1));
  values.set("file", modelFile);
  busy(assetForm, true);
  message(assetForm, "Copying and verifying the STL…");
  try {
    const listing = await api("/api/import", values);
    assetDialog.close();
    go(listing.id);
    toast("Saved the asset and its local STL copy.");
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
dropTarget($(".drop", assetForm), acceptModel);
dropTarget($(".drop", photoForm), acceptPhotos);
assetForm.onchange = () => {
  importKey = crypto.randomUUID();
  updateAssetReview();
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
