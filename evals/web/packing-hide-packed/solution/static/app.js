const list = document.getElementById("items");
const form = document.getElementById("add");
const nameInput = document.getElementById("name");
const hidePacked = document.getElementById("hide-packed");
const count = document.getElementById("count");

function updateCount() {
  count.textContent = `${list.querySelectorAll(".packed").length} of ${list.children.length} packed`;
}

hidePacked.addEventListener("change", () => list.classList.toggle("hide-packed", hidePacked.checked));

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
    updateCount();
  });
  label.append(box, " ", item.name);
  row.append(label);
  list.append(row);
  updateCount();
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
