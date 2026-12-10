import { search, score } from "./static/search.js";
import assert from "node:assert";
const items = ["The.Lord.of.the.Rings.2001/", "Lord.of.War.2005/", "Inception (2010)/", "Interstellar.2014/", "Amélie (2001)/"].map(name => ({name}));
const names = q => search(q, items).map(i => i.name);
assert.equal(names("lord rings")[0], "The.Lord.of.the.Rings.2001/");
assert.deepEqual(names("inceptoin"), []);                   // no typo correction
assert.equal(names("lotr")[0], "The.Lord.of.the.Rings.2001/"); // scattered letters
assert.equal(names("amelie")[0], "Amélie (2001)/");           // accents
assert.deepEqual(names("2001").sort(), ["Amélie (2001)/", "The.Lord.of.the.Rings.2001/"]);
assert.equal(score("xyzq", "Inception"), 0);
assert.equal(names("").length, 5);
console.log("search ok");
