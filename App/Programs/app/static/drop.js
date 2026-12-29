// A file can be dropped on any page. The form that adds it is on every page, and also works without this script.
// A paper goes in when the person also said if the original came by post. A saved email never is an original, so it goes in at once.
const form = document.querySelector("form.add");
if (form) {
  const box = form.querySelector("input[type=file]"), choices = [...form.querySelectorAll("input[name=original]")];
  const list = form.closest("details");
  const send = () => {
    if (!box.files.length) return;
    const email = box.files[0].name.toLowerCase().endsWith(".eml");
    if (email || choices.some(one => one.checked)) form.submit();
    else { list.open = true; choices[0].focus(); }
  };
  document.addEventListener("dragover", event => { event.preventDefault(); list.open = true; form.classList.add("over"); });
  document.addEventListener("dragleave", event => { if (!event.relatedTarget) form.classList.remove("over"); });
  document.addEventListener("drop", event => {
    event.preventDefault();
    form.classList.remove("over");
    if (event.dataTransfer.files.length !== 1) return;  // one paper at a time, so that nobody mixes up two clients
    box.files = event.dataTransfer.files;
    send();
  });
  box.addEventListener("change", send);
  choices.forEach(one => one.addEventListener("change", send));
}
