import { longDate } from "./dates.mjs";

export function row(book) {
  const item = document.createElement("li");
  const title = document.createElement("strong");
  title.textContent = book.title;
  const when = document.createElement("span");
  when.className = "when";
  when.textContent = book.finished ? `finished ${longDate(book.finished)}` : `added ${longDate(book.added)}`;
  item.append(title, ` by ${book.author}, `, when);
  return item;
}
