/** Save text lines as a .txt file in the browser (every log box's Download). */
export function downloadLines(name: string, lines: string[]): void {
  const url = URL.createObjectURL(new Blob([lines.join(String.fromCharCode(10)) + String.fromCharCode(10)], { type: "text/plain;charset=utf-8" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name.replace(/[^\w.-]+/g, "-") });
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
export const stamp = () => new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-");
