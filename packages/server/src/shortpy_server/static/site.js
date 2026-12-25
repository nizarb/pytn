"use strict";

// Copy buttons: <button data-copy="text">Copy</button>
async function copy(button) {
  const label = button.dataset.label ??= button.textContent;
  try {
    await navigator.clipboard.writeText(button.dataset.copy);
    button.textContent = "Copied";
  } catch {
    // Clipboard access can be refused, so let the person copy it themselves.
    window.prompt("Copy this link:", button.dataset.copy);
  }
  clearTimeout(button.timer);
  button.timer = setTimeout(() => { button.textContent = label; }, 1600);
}

document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-copy]");
  if (button) copy(button);
});

document.addEventListener("submit", (event) => {
  const question = event.target.dataset.confirm;
  if (question && !window.confirm(question)) event.preventDefault();
});

// The package link builder on the home page.
const builder = document.getElementById("builder");
if (builder) {
  const name = builder.elements.name;
  const ending = document.getElementById("ending");
  const copyButton = document.getElementById("copy");
  const path = () => {
    const target = builder.elements.target.value;
    const clean = name.value.trim() || name.placeholder;
    return `/p/${encodeURIComponent(clean)}${target ? `/${target}` : ""}`;
  };
  const update = () => {
    name.style.width = `${Math.max((name.value || name.placeholder).length, 4)}ch`;
    ending.textContent = builder.elements.target.value ? `/${builder.elements.target.value}` : "";
    copyButton.dataset.copy = builder.dataset.base + path();
  };
  builder.addEventListener("input", update);
  builder.addEventListener("submit", (event) => {
    event.preventDefault();
    window.location.assign(path());
  });
  document.getElementById("buttons").hidden = false;
  update();
}
