const list = document.getElementById("items");
const form = document.getElementById("add");
const nameInput = document.getElementById("name");

function addItem(item) {
  const row = document.createElement("li");
  row.className = "item";
  row.classList.toggle("packed", item.packed);
  const label = document.createElement("label");
  const box = document.createElement("input");
  box.type = "checkbox";
  box.checked = item.packed;
  box.addEventListener("change", () => {
    item.packed = box.checked;
    row.classList.toggle("packed", item.packed);
  });
  label.append(box, " ", item.name);
  row.append(label);
  list.append(row);
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const name = nameInput.value.trim();
  if (!name) return;
  addItem({ name, packed: false });
  nameInput.value = "";
});

fetch("/api/items")
  .then((response) => response.json())
  .then((items) => items.forEach(addItem));
