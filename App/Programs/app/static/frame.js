// The lists of the header, the search bar and the client page. The menu on a phone is in staff.js. Every page also works without this script.

// Only one list of the header is open, and Escape closes it
const drops = [...document.querySelectorAll("details.drop")];
document.addEventListener("click", event => drops.forEach(one => { if (!one.contains(event.target)) one.open = false; }));
drops.forEach(one => one.addEventListener("keydown", event => { if (event.key === "Escape") { one.open = false; one.querySelector("summary").focus(); } }));

// Names of clients while a person types. The button "Ask" sends the words as a question
const find = document.querySelector("form.find"), hits = find && find.querySelector("ul");
if (find && hits) {
  const box = find.querySelector("input[name=question]");
  let last = 0;
  const shut = () => { hits.hidden = true; };
  box.addEventListener("input", () => {
    const mine = ++last, words = box.value.trim();
    if (words.length < 2) return shut();
    setTimeout(() => {
      if (mine !== last) return;
      fetch("/find?words=" + encodeURIComponent(words)).then(answer => answer.ok && !answer.redirected ? answer.text() : "").then(text => {
        if (mine !== last) return;
        hits.innerHTML = text;
        hits.hidden = !text.trim();
      }).catch(shut);
    }, 150);
  });
  find.addEventListener("keydown", event => {
    const all = [box, ...hits.querySelectorAll("a")], at = all.indexOf(document.activeElement);
    if (event.key === "Escape") { shut(); box.focus(); }
    if (!hits.hidden && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
      event.preventDefault();
      all[(at + (event.key === "ArrowDown" ? 1 : -1) + all.length) % all.length].focus();
    }
  });
  document.addEventListener("click", event => { if (!find.contains(event.target)) shut(); });
}

// A button such as "Note" opens its form and goes there
document.addEventListener("click", event => {
  const link = event.target.closest("a[data-opens]"), form = link && document.querySelector(link.dataset.opens);
  if (!form) return;
  event.preventDefault();
  setTimeout(() => {  // after the lists of the header have closed
    form.open = true;
    form.scrollIntoView({block: "nearest"});
    (form.querySelector("textarea, input:not([type=hidden]), select") || form).focus();
  });
});

// Overview and Activities: one is shown at a time
const parts = [...document.querySelectorAll("[data-part]")], ways = [...document.querySelectorAll("a[data-shows]")];
if (parts.length) {
  const show = name => {
    parts.forEach(one => { one.hidden = one.dataset.part !== name; });
    ways.forEach(one => { if (one.dataset.shows === name) one.setAttribute("aria-current", "true"); else one.removeAttribute("aria-current"); });
  };
  const wanted = () => { const place = location.hash && document.getElementById(location.hash.slice(1)); return place && place.closest("[data-part]")?.dataset.part; };
  show(wanted() || document.querySelector("a[data-shows][aria-current]").dataset.shows);
  addEventListener("hashchange", () => { if (wanted()) show(wanted()); });
  document.addEventListener("click", event => {
    const way = event.target.closest("a[data-shows]");
    if (way) { event.preventDefault(); show(way.dataset.shows); if (!ways.includes(way) || way.closest("[data-part]")) document.querySelector(".views.big [aria-current]").focus(); }
  });
}

// Words and time in the list of activities
const look = document.querySelector(".look");
if (look) {
  const words = look.querySelector("input"), since = look.querySelector("select"), events = [...document.querySelectorAll("#lines .event")], months = [...document.querySelectorAll("#lines .month")], none = document.querySelector("#none");
  const pick = () => {
    const wanted = words.value.trim().toLowerCase();
    events.forEach(one => { one.hidden = !(one.textContent.toLowerCase().includes(wanted) && one.dataset.day >= since.value); });
    months.forEach(one => { let next = one.nextElementSibling, any = false; while (next && !next.matches(".month")) { any ||= !next.hidden; next = next.nextElementSibling; } one.hidden = !any; });
    none.hidden = !events.length || events.some(one => !one.hidden);
  };
  look.hidden = false;
  words.addEventListener("input", pick);
  since.addEventListener("change", pick);
}

document.querySelectorAll("button[data-copy]").forEach(one => {
  if (!navigator.clipboard) return;
  one.hidden = false;
  one.addEventListener("click", () => navigator.clipboard.writeText(one.dataset.copy).then(() => { one.textContent = "Copied"; }).catch(() => { one.textContent = "Not copied"; }));
});
document.querySelectorAll("form[data-sends] select").forEach(one => one.addEventListener("change", () => one.form.submit()));
