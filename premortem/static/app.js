"use strict";

const builder = document.querySelector("[data-autosave]");
if (builder) {
  const status = document.getElementById("save-status");
  const steps = [...builder.querySelectorAll("[data-step]")];
  const links = [...document.querySelectorAll("[data-step-link]")];
  let activeStep = 1;
  let timeout;
  let dirty = false;
  let saving = null;

  function showStep(index, focus = false) {
    if (index < 1 || index > steps.length) return;
    activeStep = index;
    steps.forEach((step) => { step.hidden = Number(step.dataset.step) !== index; });
    links.forEach((link) => {
      if (Number(link.dataset.stepLink) === index) link.setAttribute("aria-current", "step");
      else link.removeAttribute("aria-current");
    });
    if (focus) {
      const heading = steps[index - 1].querySelector("h2");
      heading.tabIndex = -1;
      heading.focus();
    }
  }

  function useHash() {
    const match = /^#step-(\d+)$/.exec(location.hash);
    if (match) showStep(Number(match[1]));
  }

  function fields(selector, transform) {
    return Object.fromEntries([...builder.querySelectorAll(selector)]
      .filter((field) => field.value !== "")
      .map((field) => [field.name, transform(field.value)]));
  }

  function save() {
    clearTimeout(timeout);
    if (saving) return saving.then((ok) => ok && (!dirty || save()));
    if (!dirty) return Promise.resolve(true);
    dirty = false;
    status.textContent = "Saving…";
    const data = new FormData(builder);
    const project = Object.fromEntries(["title", "category", "stage", "currency"].map((key) => [key, data.get(key)]));
    project.details = fields("[data-detail]", (value) => value);
    project.financials = fields("[data-finance]", Number);
    saving = fetch(builder.action, {
      method: "POST",
      headers: {"Content-Type": "application/json", "Accept": "application/json", "X-CSRF-Token": data.get("csrf")},
      body: JSON.stringify({revision: Number(data.get("revision")), project}),
    }).then(async (response) => {
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Save failed.");
      builder.elements.revision.value = result.revision;
      status.textContent = dirty ? "Unsaved changes" : "Draft saved";
      return true;
    }).catch((error) => {
      dirty = true;
      status.textContent = navigator.onLine ? error.message : "Offline · changes are unsaved";
      return false;
    }).finally(() => { saving = null; });
    return saving;
  }

  function nextStep(index) {
    location.hash = `step-${index}`;
    showStep(index, true);
  }
  document.querySelectorAll(".step-controls").forEach((element) => { element.hidden = false; });
  document.querySelectorAll("[data-go]").forEach((button) => {
    button.addEventListener("click", () => nextStep(Number(button.dataset.go)));
  });
  links.forEach((link) => link.addEventListener("click", (event) => {
    event.preventDefault();
    nextStep(Number(link.dataset.stepLink));
  }));
  showStep(activeStep);
  useHash();
  addEventListener("hashchange", useHash);
  builder.addEventListener("input", () => {
    dirty = true;
    status.textContent = "Unsaved changes";
    clearTimeout(timeout);
    timeout = setTimeout(save, 650);
  });
  addEventListener("online", save);
  addEventListener("beforeunload", (event) => {
    if (dirty || saving) event.preventDefault();
  });
  builder.addEventListener("submit", (event) => {
    event.preventDefault();
    save();
  });
  document.querySelector("[data-save-exit]").addEventListener("click", async (event) => {
    event.preventDefault();
    const target = event.currentTarget.href;
    if (await save()) location.assign(target);
  });
  document.querySelector("[data-before-run]").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    if (await save()) HTMLFormElement.prototype.submit.call(form);
  });
}

const progress = document.querySelector("[data-events]");
if (progress) {
  const state = document.getElementById("run-state");
  const stream = new EventSource(`${progress.dataset.events}?after=${progress.dataset.cursor}`);
  stream.addEventListener("progress", (event) => {
    const entry = document.createElement("li");
    entry.textContent = JSON.parse(event.data).message;
    progress.append(entry);
  });
  stream.addEventListener("state", (event) => {
    const data = JSON.parse(event.data);
    state.textContent = data.status.charAt(0).toUpperCase() + data.status.slice(1);
    if (["completed", "failed", "cancelled"].includes(data.status)) {
      stream.close();
      document.getElementById("cancel-run").hidden = true;
    }
    if (data.report) {
      const link = document.getElementById("result-link");
      link.href = `/reports/${encodeURIComponent(data.report)}`;
      link.hidden = false;
    }
  });
  stream.onerror = () => { state.textContent = "Connection lost · reconnecting"; };
}

document.querySelectorAll("[data-copy]").forEach((button) => button.addEventListener("click", async () => {
  const field = document.getElementById(button.dataset.copy);
  field.select();
  try {
    await navigator.clipboard.writeText(field.value);
    document.getElementById("copy-status").textContent = "Link copied.";
  } catch {
    document.getElementById("copy-status").textContent = "Link selected. Use your device’s copy command.";
  }
}));

function openLinkedDetails() {
  const target = document.getElementById(location.hash.slice(1));
  if (target?.tagName === "DETAILS") target.open = true;
}
addEventListener("hashchange", openLinkedDetails);
openLinkedDetails();
