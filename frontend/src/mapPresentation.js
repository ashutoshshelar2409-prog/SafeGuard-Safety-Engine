export const STREET_TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";

export function popup(title, description) {
  const content = document.createElement("div");
  const heading = document.createElement("strong");
  heading.textContent = title;
  content.append(heading, document.createElement("br"), document.createTextNode(description));
  return content;
}

