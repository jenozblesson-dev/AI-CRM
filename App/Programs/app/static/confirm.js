// The button stays off until the person has chosen how they know. The app checks it again, so this is only a help.
for (const form of document.querySelectorAll("form")) {
  const ways = form.querySelectorAll("input[name=way]");
  const button = form.querySelector("button.confirm");
  if (!ways.length || !button) continue;
  const look = () => { button.disabled = ![...ways].some(way => way.checked); };
  ways.forEach(way => way.addEventListener("change", look));
  look();
}
