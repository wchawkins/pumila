import { row } from "./list.js";

const status = document.getElementById("status");
const list = document.getElementById("books");

async function load() {
  const response = await fetch("/api/books");
  if (!response.ok) {
    status.textContent = "The books couldn't be loaded.";
    return;
  }
  const books = await response.json();
  books.sort((a, b) => b.added.localeCompare(a.added));
  list.replaceChildren(...books.map(row));
  const left = books.filter((book) => !book.finished).length;
  status.textContent = `${books.length} books, ${left} to read`;
}

load();
