import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { registerFlow } from "./flow.js";
import { countryFromText, countryLabel, stateFromText, stateLabel } from "../edit/picker.js";
import { popsShares } from "../edit/shares.js";
import { giveOp, keyFromName, mergeOp, moveOp, newStateOp, removeStateOp, validKey } from "../features/border-ops.js";
// ---------- the borders jobs as questions: move, give, make a new state, merge, remove an empty state ----------
// Each flow sends exactly the edit the matching box in features/states.js sends (both use features/border-ops.js).
const selectedIds = () => [...S.editSel].map((i) => S.D.provinces[i]);
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const emptyStates = () => S.D.states.filter((s) => !s.sea && !s.provinces);

// "what happens to the people" as radios, the third one showing the hand-set shares under it
function sharesField(name) {
  return {
    kind: "custom", name,
    html: (a) => {
      const sh = a[name] || {};
      return `<div class="field"><label for="ff-${name}P">Percent of the old owner's people in that state who go</label><input type="text" id="ff-${name}P" class="plain narrow" value="${esc(sh.pop_share || "")}" placeholder="e.g. 30" autocomplete="off"></div>
        <div class="field"><label for="ff-${name}B">Percent of the building levels that go</label><input type="text" id="ff-${name}B" class="plain narrow" value="${esc(sh.building_share || "")}" placeholder="e.g. 30" autocomplete="off"></div>
        <p class="hint">A share of the old owner's people and building levels in that state. Leave a box empty to keep that one in proportion.</p>`;
    },
    read: () => popsShares("ff-" + name, "custom"),
  };
}
function peopleField(name, withLabel, move, stay) {
  return {
    kind: "radios", name, label: withLabel, default: "share",
    options: [
      { value: "share", label: move },
      { value: "stay", label: stay },
      { value: "custom", label: "Set the shares by hand", reveal: [sharesField(name + "Shares")] },
    ],
    validate: (v) => (v ? null : "Choose what happens to the people and buildings"),
  };
}
const peopleWords = { share: "go with the land, in proportion", stay: "stay where they are", custom: "shares set by hand" };
const sharesOf = (a, name) => (a[name] === "custom" ? a[name + "Shares"] || {} : {});
const peopleRow = (a, name, words = peopleWords) => ({
  label: "People and buildings",
  value: a[name] === "custom" ? `${words.custom}: ${sharesText(a[name + "Shares"])}` : words[a[name]] || "",
  page: "main",
});
function sharesText(sh = {}) {
  const parts = [];
  if (sh.pop_share) parts.push(`${sh.pop_share}% of the people`);
  if (sh.building_share) parts.push(`${sh.building_share}% of the buildings`);
  return parts.join(", ") || "all in proportion";
}
const provincesRow = (ctx) => ({ label: "Provinces", value: plural(ctx.landCount, "province") + ` (${selectedIds().slice(0, 6).join(", ")}${ctx.landCount > 6 ? ", …" : ""})`, page: null });

function stateValidate(v, a, ctx) {
  const s = stateFromText(v);
  if (!v || !v.trim()) return "Type the state's name, or use Pick on map";
  if (!s) return "That isn't a land state in this mod. Pick one from the list, or use Pick on map";
  return null;
}

export function setup() {
  registerFlow({
    id: "move", group: "borders", start: "land",
    offer: (ctx) => (ctx.landCount && !ctx.waterIds.length ? { label: "Move them to another state" } : null),
    pages: [{
      id: "main", question: "Which state should they join?",
      hint: "The provinces change state. Their owners stay the same.",
      details: { title: "What is a state?", text: "A state is a group of provinces that the game treats as one place: it has one name, one pile of resources and one set of towns. Moving provinces redraws the border between two states.", guide: "g-borders" },
      fields: [
        { kind: "state", name: "to", label: "State", what: "to move them to",
          validate: (v, a, ctx) => {
            const m = stateValidate(v, a, ctx); if (m) return m;
            const s = stateFromText(v), own = new Set([...S.editSel].map((i) => S.D.pstate[i]));
            return own.size === 1 && S.D.states[[...own][0]] === s ? "They are already in that state. Choose a different one" : null;
          } },
        peopleField("pops", "What happens to the people and buildings living there?", "They move with the provinces", "They stay where they are"),
      ],
    }],
    check: (a, ctx) => [provincesRow(ctx), { label: "Move to", value: (stateFromText(a.to) ? stateLabel(stateFromText(a.to)) : a.to), page: "main" }, peopleRow(a, "pops", { share: "They move with the provinces", stay: "They stay where they are", custom: "Shares set by hand" })],
    send: (a) => moveOp({ provinces: selectedIds(), to: stateFromText(a.to).key, pops: a.pops, shares: sharesOf(a, "pops") }),
    confirm: (a, j, ctx) => `Moved ${plural(selectedIds().length, "province")} to ${stateFromText(a.to).name}`,
  });

  registerFlow({
    id: "give", group: "borders", start: "land",
    offer: (ctx) => (ctx.landCount && !ctx.waterIds.length ? { label: "Give them to another country" } : null),
    pages: [{
      id: "main", question: "Which country should get them?",
      hint: "The provinces stay in their states. Only the owner changes.",
      details: { title: "What is a split state?", text: "When one state has provinces owned by two countries, the game calls it a split state. Giving only part of a state to another country makes one.", guide: "g-borders" },
      fields: [
        { kind: "country", name: "country", label: "Country", what: "to give them to",
          validate: (v) => (!v || !v.trim() ? "Type the country's name or tag, or use Pick on map" : countryFromText(v) ? null : "That isn't a country in this mod. Pick one from the list, or use Pick on map") },
        peopleField("pops", "What happens to the people and buildings living there?", "They go with the land", "They stay with the old owner"),
      ],
    }],
    check: (a, ctx) => [provincesRow(ctx), { label: "Give to", value: countryFromText(a.country) ? countryLabel(countryFromText(a.country)) : a.country, page: "main" }, peopleRow(a, "pops", { share: "They go with the land", stay: "They stay with the old owner", custom: "Shares set by hand" })],
    send: (a) => giveOp({ provinces: selectedIds(), country: countryFromText(a.country).tag, pops: a.pops, shares: sharesOf(a, "pops") }),
    confirm: (a) => `Gave ${plural(selectedIds().length, "province")} to ${countryFromText(a.country).name}`,
  });

  registerFlow({
    id: "new_state", group: "borders", start: "land",
    offer: (ctx) => (ctx.landCount && !ctx.waterIds.length ? { label: "Make them a new state" } : null),
    pages: [{
      id: "main", question: "What is the new state called?",
      details: { title: "What is a state?", text: "A state is a group of provinces that the game treats as one place: it has one name, one pile of resources and one set of towns. The new state takes a share of the old state's land, resources, homelands and claims.", guide: "g-actions" },
      fields: [
        { kind: "text", name: "name", label: "Name", hint: "For example Lower Lusatia",
          validate: (v) => (v && v.trim() ? null : "Give the new state a name") },
        { kind: "text", name: "key", label: "Key", hint: "The name the game files use. It fills in by itself from the name.", mono: true, autoFrom: { field: "name", fn: keyFromName },
          validate: (v) => (validKey((v || "").trim().toUpperCase()) ? null : "Give the state a key like STATE_LOWER_LUSATIA: capital letters, numbers and underscores") },
        peopleField("pops", "What happens to the people and buildings living there?", "They go with the provinces", "They stay where they are"),
      ],
    }],
    check: (a, ctx) => [provincesRow(ctx), { label: "Name", value: (a.name || "").trim(), page: "main" }, { label: "Key", value: (a.key || "").trim().toUpperCase(), page: "main" },
      peopleRow(a, "pops", { share: "They go with the provinces", stay: "They stay where they are", custom: "Shares set by hand" }),
      { label: "Town spots", value: `Start at ${selectedIds()[0]}; change them later`, page: null }],
    send: (a) => newStateOp({ provinces: selectedIds(), key: a.key.trim().toUpperCase(), name: a.name.trim(), pops: a.pops, shares: sharesOf(a, "pops") }),
    confirm: (a) => `Made the state ${a.name.trim()}`,
  });

  registerFlow({
    id: "merge", group: "borders", start: "none",
    offer: () => ({ label: "Merge two states" }),
    pages: [{
      id: "main", question: "Which state should go?",
      details: { title: "What happens to the state that goes?", text: "Everything in it goes into the other state: its provinces, people, buildings, land and resources. The state that goes is removed. Other files that still name it are listed when you save.", guide: "g-actions" },
      fields: [
        { kind: "state", name: "from", label: "State that goes", what: "to merge", validate: stateValidate },
        { kind: "state", name: "into", label: "Which state should it join?", what: "to merge it into",
          validate: (v, a, ctx) => {
            const m = stateValidate(v, a, ctx); if (m) return m;
            const x = stateFromText(a.from), y = stateFromText(v);
            return x && y && x === y ? "Choose a different state: a state can't join itself" : null;
          } },
      ],
    }],
    check: (a) => {
      const x = stateFromText(a.from), y = stateFromText(a.into);
      if (!x || !y) return [{ label: "Merge", value: "One of the states is no longer there. Press Change and choose again.", page: "main" }];
      return [{ label: "State that goes", value: stateLabel(x), page: "main" }, { label: "Joins", value: stateLabel(y), page: "main" },
        { label: "What happens", value: `${x.name}'s provinces, pops, buildings, land and resources go into ${y.name}, and ${x.name} is removed. You can undo this.`, page: null }];
    },
    send: (a) => mergeOp({ from: stateFromText(a.from).key, into: stateFromText(a.into).key }),
    confirm: (a) => `Merged ${stateFromText(a.from).name} into ${stateFromText(a.into).name}`,
    after: () => { S.editSel.clear(); },
  });

  registerFlow({
    id: "remove_state", group: "borders", start: "none",
    offer: () => (emptyStates().length ? { label: "Remove an empty state" } : null),
    pages: [{
      id: "main", question: "Which empty state should be removed?",
      hint: "These states have no provinces left.",
      details: { title: "What is an empty state?", text: "A state with no provinces left, for example after you moved all its provinces away. It does nothing in the game, so it can be removed.", guide: "g-actions" },
      fields: [{
        kind: "radios", name: "state", label: "Empty states",
        options: () => emptyStates().map((s) => ({ value: s.key, label: stateLabel(s) })),
        validate: (v) => (v ? null : "Choose a state to remove"),
      }],
    }],
    check: (a) => { const s = S.D.states.find((x) => x.key === a.state); return [{ label: "Remove", value: s ? stateLabel(s) : a.state, page: "main" }]; },
    send: (a) => removeStateOp({ state: a.state }),
    confirm: (a) => { const s = S.D.states.find((x) => x.key === a.state); return `Removed ${s ? s.name : a.state}`; },
  });
}
