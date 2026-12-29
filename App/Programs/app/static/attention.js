// The page shows the facts at once. The lines of the AI take their place when they are ready. Without an answer, the facts stay.
for (const place of document.querySelectorAll("[data-lines]")) {
  fetch(place.dataset.lines).then(answer => answer.ok && !answer.redirected ? answer.text() : "").then(text => { if (text) place.innerHTML = text; }).catch(() => {});
}
