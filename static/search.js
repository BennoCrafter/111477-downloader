// Ranked fuzzy search: every query word must match a name word exactly, as a prefix,
// as a substring, or as scattered letters (e.g. "lotr"); better matches score higher.
// Names are normalized once (prepare) so a keystroke over ~20k items only does the scoring.

const norm = (s) =>
  s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

const isNumber = (t) => /^\d+$/.test(t); // years etc. must match whole, not as scattered digits
const isSubsequence = (t, s) => { let i = 0; for (const c of s) if (c === t[i]) i++; return i === t.length; };

function wordScore(t, w) {
  if (w === t) return 10;
  if (w.startsWith(t)) return 6 + (2 * t.length) / w.length;
  if (w.includes(t)) return 3;
  return 0;
}

export function prepare(items) {
  for (const item of items) {
    item._n = norm(item.name);
    item._w = item._n.split(" ");
    item._c = item._n.replaceAll(" ", "");
  }
  return items;
}

function scorePrepared(q, tokens, item) {
  let total = 0;
  for (const t of tokens) {
    let best = 0;
    for (const w of item._w) best = Math.max(best, wordScore(t, w));
    if (best) total += best;
    else if (!isNumber(t) && isSubsequence(t, item._c)) total += 1;
    else return 0;
  }
  if (item._n.includes(q)) total += 5;
  return total - item._n.length / 1000; // tie-break: shorter names first
}

export const score = (query, name) => (norm(query) ? scorePrepared(norm(query), norm(query).split(" "), prepare([{ name }])[0]) : 1);

export function search(query, items) {
  const q = norm(query);
  if (!q) return items;
  if (items.length && items[0]._n === undefined) prepare(items);
  const tokens = q.split(" ");
  const hits = [];
  for (const item of items) {
    const s = scorePrepared(q, tokens, item);
    if (s > 0) hits.push([s, item]);
  }
  return hits.sort((a, b) => b[0] - a[0]).map(([, item]) => item);
}
