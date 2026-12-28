const KIND_LABELS = { swap: "Same photo, new clothes", new: "New photo" };
const POLL_MILLISECONDS = 1000;
const STOPPED_MESSAGE = "mitate has stopped. Start it again with: mitate web";
const ENDED_STATUSES = new Set(["done", "failed", "cancelled"]);

const form = document.querySelector("#form");
const formMessage = document.querySelector("#form-message");
const generateButton = document.querySelector("#generate");
const results = document.querySelector("#results");
const viewer = document.querySelector("#viewer");
const confirmDialog = document.querySelector("#confirm");
const themeButton = document.querySelector("#theme");

const drops = new Map();
let pointedDrop = null;
let viewedPicture = null;
// null shows the pictures of every folder; "" shows those in no folder.
let galleryFolder = null;

function isDark() {
  const chosen = document.documentElement.dataset.theme;
  if (chosen) return chosen === "dark";
  return matchMedia("(prefers-color-scheme: dark)").matches;
}

function showThemeButton() {
  const label = isDark() ? "Switch to light mode" : "Switch to dark mode";
  themeButton.textContent = isDark() ? "☀" : "☾";
  themeButton.title = label;
  themeButton.setAttribute("aria-label", label);
}

themeButton.addEventListener("click", () => {
  const theme = isDark() ? "light" : "dark";
  document.documentElement.dataset.theme = theme;
  localStorage.setItem("theme", theme);
  showThemeButton();
});
showThemeButton();

for (const zone of document.querySelectorAll(".drop")) {
  drops.set(zone.dataset.field, setUpDrop(zone));
}

function setUpDrop(zone) {
  zone.append(document.querySelector("#drop-template").content.cloneNode(true));
  const drop = { zone, file: null, cut: 0 };
  const input = zone.querySelector("input[type=file]");
  const slider = zone.querySelector(".cut input");
  zone.querySelector(".drop-prompt").textContent = zone.dataset.prompt;
  zone.querySelector(".cut").hidden = !zone.dataset.cut;

  zone.querySelector(".drop-empty").addEventListener("click", () => input.click());
  input.addEventListener("change", () => {
    if (input.files.length > 0) setDropFile(drop, input.files[0]);
    input.value = "";
  });
  zone.querySelector(".drop-clear").addEventListener("click", () => setDropFile(drop, null));
  slider.addEventListener("input", () => showCut(drop, Number(slider.value)));

  zone.addEventListener("pointerenter", () => { pointedDrop = drop; });
  zone.addEventListener("pointerleave", () => { pointedDrop = null; });
  zone.addEventListener("dragover", () => zone.classList.add("over"));
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (event) => {
    zone.classList.remove("over");
    const picture = firstPicture(event.dataTransfer.files);
    if (picture) {
      setDropFile(drop, picture);
    } else {
      showFormMessage("That isn't a picture file. If it came from a web page, copy the picture and paste it here.", true);
    }
  });
  return drop;
}

function setDropFile(drop, file) {
  const { zone } = drop;
  const image = zone.querySelector(".thumb img");
  URL.revokeObjectURL(image.src);
  drop.file = file;
  zone.querySelector(".cut input").value = 0;
  showCut(drop, 0);
  zone.querySelector(".drop-empty").hidden = file !== null;
  zone.querySelector(".drop-filled").hidden = file === null;
  if (file !== null) {
    image.src = URL.createObjectURL(file);
    zone.querySelector(".drop-name").textContent = file.name || "Pasted picture";
    showFormMessage("");
  }
}

function showCut(drop, cut) {
  const shade = drop.zone.querySelector(".cut-shade");
  drop.cut = cut;
  shade.hidden = cut === 0;
  shade.style.height = `${cut * 100}%`;
}

function firstPicture(files) {
  return [...files].find((file) => file.type.startsWith("image/")) ?? null;
}

function isShown(drop) {
  return drop.zone.closest("[hidden]") === null;
}

// A picture dropped outside a drop area would otherwise replace the page.
for (const type of ["dragover", "drop"]) {
  window.addEventListener(type, (event) => event.preventDefault());
}

document.addEventListener("paste", (event) => {
  const picture = firstPicture(event.clipboardData.files);
  if (!picture) return;
  const target = pointedDrop ?? [...drops.values()].find((drop) => isShown(drop) && drop.file === null);
  if (target) {
    event.preventDefault();
    setDropFile(target, picture);
  }
});

function syncChoices() {
  const bodySource = form.elements.body_source.value;
  for (const section of form.querySelectorAll("[data-body]")) {
    section.hidden = section.dataset.body !== bodySource;
  }
  const makesNew = form.querySelector("input[name=kinds][value=new]").checked;
  for (const radio of form.elements.framing) {
    radio.disabled = !makesNew;
  }
}

form.addEventListener("change", syncChoices);
syncChoices();

function showFormMessage(text, isError = false) {
  formMessage.textContent = text;
  formMessage.classList.toggle("error", isError);
}

function readForm() {
  const person = drops.get("person").file;
  const outfit = drops.get("outfit_photo");
  const outfitWords = form.elements.outfit_words.value.trim();
  const kinds = [...form.querySelectorAll("input[name=kinds]:checked")].map((box) => box.value);
  if (person === null) return { problem: "Add a photo of yourself first." };
  if (outfit.file === null && outfitWords === "") return { problem: "Add an outfit: a photo, a description, or both." };
  if (kinds.length === 0) return { problem: "Choose at least one picture to make." };

  const data = new FormData();
  data.append("person", person);
  data.append("outfit_words", outfitWords);
  if (outfit.file !== null) {
    data.append("outfit_photo", outfit.file);
    data.append("outfit_top_cut", outfit.cut);
  }
  data.append("setting", form.elements.setting.value);
  data.append("expression", form.elements.expression.value);
  const bodySource = form.elements.body_source.value;
  const body = drops.get("body_photo");
  if (bodySource === "words") {
    data.append("body_words", form.elements.body_words.value);
  } else if (bodySource === "photo" && body.file !== null) {
    data.append("body_photo", body.file);
    data.append("body_top_cut", body.cut);
  }
  for (const kind of kinds) data.append("kinds", kind);
  data.append("framing", form.elements.framing.value);
  data.append("folder", form.elements.folder.value);
  return { data };
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const { data, problem } = readForm();
  if (problem) {
    showFormMessage(problem, true);
    return;
  }
  showFormMessage("");
  generateButton.disabled = true;
  try {
    const response = await fetch("/api/fittings", { method: "POST", body: data });
    const reply = await response.json();
    if (response.ok) {
      followJob(reply);
    } else {
      const detail = typeof reply.detail === "string" ? reply.detail : "mitate could not read that request.";
      showFormMessage(detail, true);
    }
  } catch {
    showFormMessage(STOPPED_MESSAGE, true);
  } finally {
    generateButton.disabled = false;
  }
});

async function followJob(firstState) {
  document.querySelector("#results-empty").hidden = true;
  const group = document.createElement("div");
  group.className = "job";
  const bar = document.createElement("div");
  bar.className = "job-bar";
  const cancelButton = document.createElement("button");
  cancelButton.type = "button";
  cancelButton.className = "link";
  cancelButton.textContent = "Cancel";
  bar.append(cancelButton);
  const error = document.createElement("p");
  error.className = "job-error";
  error.hidden = true;
  const tiles = document.createElement("div");
  tiles.className = "job-tiles";
  group.append(bar, error, tiles);
  results.prepend(group);

  const tileByIndex = firstState.kinds.map((kind) => {
    const tile = newTile();
    tile.querySelector("figcaption").textContent = KIND_LABELS[kind];
    tile.querySelector(".tile-picture").hidden = true;
    tile.querySelector(".tile-wait").hidden = false;
    tiles.append(tile);
    return tile;
  });

  cancelButton.addEventListener("click", () => {
    cancelButton.disabled = true;
    // The next poll shows the outcome, or that mitate has stopped.
    fetch(`/api/fittings/${firstState.id}`, { method: "DELETE" }).catch(() => {});
  });

  let job = firstState;
  let shownCount = 0;
  let pictureStarted = null;
  while (true) {
    for (; shownCount < job.pictures.length; shownCount += 1) {
      fillTile(tileByIndex[shownCount], job.pictures[shownCount]);
      pictureStarted = Date.now();
    }
    if (job.status === "running" && pictureStarted === null) pictureStarted = Date.now();
    const waiting = tileByIndex.slice(shownCount);
    waiting.forEach((tile, position) => {
      showWaiting(tile, waitingState(job.status, position, pictureStarted));
    });
    if (job.status === "failed") {
      error.textContent = job.error;
      error.hidden = false;
    }
    if (job.status === "cancelled") {
      for (const tile of waiting) tile.remove();
    }
    if (ENDED_STATUSES.has(job.status)) {
      bar.remove();
      tidyResults();
      loadPictures();
      return;
    }

    await new Promise((resolve) => setTimeout(resolve, POLL_MILLISECONDS));
    try {
      const response = await fetch(`/api/fittings/${job.id}`);
      if (!response.ok) throw new Error(`Status ${response.status}`);
      job = await response.json();
    } catch {
      job = { ...job, status: "failed", error: STOPPED_MESSAGE };
    }
  }
}

function waitingState(status, position, pictureStarted) {
  if (status === "failed") return { name: "failed", text: "Not made" };
  if (status === "queued") return { name: "queued", text: "Waiting for its turn" };
  if (position > 0) return { name: "queued", text: "Up next" };
  const seconds = Math.floor((Date.now() - pictureStarted) / 1000);
  const clock = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  return { name: "running", text: `Making it… ${clock}` };
}

function showWaiting(tile, state) {
  const wait = tile.querySelector(".tile-wait");
  wait.className = `tile-wait ${state.name}`;
  wait.querySelector(".tile-status").textContent = state.text;
}

// Removes the groups that deleting or cancelling left without a tile.
function tidyResults() {
  for (const group of results.querySelectorAll(".job")) {
    if (group.querySelector(".tile") === null && group.querySelector(".job-error").hidden) {
      group.remove();
    }
  }
  document.querySelector("#results-empty").hidden = results.childElementCount > 0;
}

function newTile() {
  return document.querySelector("#tile-template").content.firstElementChild.cloneNode(true);
}

function fillTile(tile, picture) {
  const button = tile.querySelector(".tile-picture");
  const image = button.querySelector("img");
  const deleteButton = tile.querySelector(".tile-delete");
  tile.dataset.url = picture.url;
  image.src = picture.url;
  image.alt = describe(picture);
  button.hidden = false;
  button.addEventListener("click", () => openViewer(picture));
  deleteButton.hidden = false;
  deleteButton.addEventListener("click", () => deletePicture(picture));
  tile.querySelector(".tile-wait").hidden = true;
  tile.querySelector("figcaption").textContent = describe(picture);
}

function describe(picture) {
  let outfit = picture.outfit_words;
  if (picture.from_outfit_photo) {
    outfit = outfit ? `Outfit from a photo, with ${outfit}` : "Outfit from a photo";
  }
  return `${KIND_LABELS[picture.kind]} · ${outfit}`;
}

function openViewer(picture) {
  const made = new Date(picture.created).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  const parts = [describe(picture), picture.setting, picture.expression, picture.folder, made].filter(Boolean);
  const image = viewer.querySelector("img");
  viewedPicture = picture;
  image.src = picture.url;
  image.alt = describe(picture);
  viewer.querySelector(".viewer-caption").textContent = parts.join(" · ");
  viewer.querySelector("a").href = picture.url;
  viewer.showModal();
}

viewer.addEventListener("click", (event) => {
  if (event.target === viewer) viewer.close();
});

document.querySelector("#viewer-delete").addEventListener("click", () => deletePicture(viewedPicture));

function confirmDelete() {
  return new Promise((resolve) => {
    confirmDialog.addEventListener("close", () => resolve(confirmDialog.returnValue === "delete"), { once: true });
    confirmDialog.returnValue = "";
    confirmDialog.showModal();
  });
}

async function deletePicture(picture) {
  if (!(await confirmDelete())) return;
  try {
    const response = await fetch(picture.url, { method: "DELETE" });
    if (!response.ok) throw new Error(`Status ${response.status}`);
  } catch {
    viewer.close();
    showStopped();
    return;
  }
  viewer.close();
  for (const tile of document.querySelectorAll(".tile")) {
    if (tile.dataset.url === picture.url) tile.remove();
  }
  tidyResults();
  if (!document.querySelector("#gallery").hidden) showGallery();
}

function showStopped() {
  showFormMessage(STOPPED_MESSAGE, true);
  const stopped = document.querySelector("#gallery-stopped");
  stopped.textContent = STOPPED_MESSAGE;
  stopped.hidden = false;
}

// Returns every saved picture, or null when mitate cannot be reached, and
// offers the folders in use as choices for the next fitting.
async function loadPictures() {
  let pictures;
  try {
    const response = await fetch("/api/pictures");
    if (!response.ok) throw new Error(`Status ${response.status}`);
    pictures = await response.json();
  } catch {
    return null;
  }
  document.querySelector("#folders").replaceChildren(...folderNames(pictures).map((name) => {
    const option = document.createElement("option");
    option.value = name;
    return option;
  }));
  return pictures;
}

function folderNames(pictures) {
  const names = new Set(pictures.map((picture) => picture.folder).filter(Boolean));
  return [...names].sort((a, b) => a.localeCompare(b));
}

async function showGallery() {
  const grid = document.querySelector("#gallery-grid");
  const empty = document.querySelector("#gallery-empty");
  const pictures = await loadPictures();
  if (pictures === null) {
    showStopped();
    return;
  }
  document.querySelector("#gallery-stopped").hidden = true;
  const names = folderNames(pictures);
  if (galleryFolder && !names.includes(galleryFolder)) galleryFolder = null;
  showFolderChoices(names, pictures);
  const shown = pictures.filter((picture) => galleryFolder === null || picture.folder === galleryFolder);
  empty.hidden = shown.length > 0;
  grid.replaceChildren(...shown.map((picture) => {
    const tile = newTile();
    fillTile(tile, picture);
    return tile;
  }));
}

function showFolderChoices(names, pictures) {
  const bar = document.querySelector("#gallery-folders");
  bar.hidden = names.length === 0;
  const choices = [[null, "All"], ...names.map((name) => [name, name]), ["", "No folder"]];
  bar.replaceChildren(...choices.map(([folder, label]) => {
    const count = pictures.filter((picture) => folder === null || picture.folder === folder).length;
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = `${label} (${count})`;
    button.setAttribute("aria-pressed", String(folder === galleryFolder));
    button.addEventListener("click", () => {
      galleryFolder = folder;
      showGallery();
    });
    return button;
  }));
}

function showPage() {
  const name = location.hash === "#gallery" ? "gallery" : "fitting";
  for (const page of document.querySelectorAll(".page")) {
    page.hidden = page.id !== name;
  }
  for (const tab of document.querySelectorAll(".tabs a")) {
    if (tab.dataset.page === name) {
      tab.setAttribute("aria-current", "page");
    } else {
      tab.removeAttribute("aria-current");
    }
  }
  if (name === "gallery") showGallery();
}

window.addEventListener("hashchange", showPage);
showPage();
loadPictures();
