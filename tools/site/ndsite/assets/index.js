// Index: one section per device family, a switch between them; in each, search, filters and
// sorting over the cards already on the page. State in the URL hash: family (the first one
// needs none), the query, the filters, the sort. Without scripts every section shows, as a list.
(function () {
  "use strict";
  var sections = Array.prototype.slice.call(document.querySelectorAll("section.family"));
  if (!sections.length) return;
  var first = sections[0].dataset.family;
  var switchLinks = Array.prototype.slice.call(document.querySelectorAll(".family-switch a"));
  var evRank = {
    "none-recorded": 0, partial: 1, leaddbs3: 2,
    stated: 0, "shape-drawn": 1, "contact-drawn": 2, "layout-drawn": 3,
    manufacturer: 0, "sources-differ": 1, regulatory: 2, "third-party": 3
  };
  var numeric = { contacts: 1, diam: 1, span: 1, pitch: 1, statements: 1 };

  // A filter with data-multi holds a space-separated list on each card: an option keeps the
  // cards that list it (common.select_filter).
  function has(c, s, value) {
    var v = c.d[s.dataset.filter];
    if (s.dataset.multi !== undefined) return (" " + v + " ").indexOf(" " + value + " ") !== -1;
    return v === value;
  }
  var collator = new Intl.Collator("en", { numeric: true, sensitivity: "base" });

  function byKey(key) {
    if (numeric[key]) {
      return function (a, b) { return parseFloat(a.d[key]) - parseFloat(b.d[key]) || collator.compare(a.d.name, b.d.name); };
    }
    if (key === "ev") {
      return function (a, b) { return evRank[a.d.ev] - evRank[b.d.ev] || collator.compare(a.d.name, b.d.name); };
    }
    if (key === "vendor") {
      return function (a, b) { return collator.compare(a.d.vendor, b.d.vendor) || collator.compare(a.d.name, b.d.name); };
    }
    return function (a, b) { return collator.compare(a.d.name, b.d.name); };
  }

  // A query is split as the cards' search words are (common.search_text): runs of letters and
  // digits; every run must be found.
  function matches(c, terms) {
    return terms.every(function (t) { return c.d.search.indexOf(t) !== -1; });
  }

  function Family(section) {
    var name = section.dataset.family;
    var form = section.querySelector(".controls");
    var list = section.querySelector("ul.cards");
    var cards = Array.prototype.slice.call(list.children).map(function (li) {
      return { el: li, d: li.dataset };
    });
    var q = form.elements.q;
    var sort = form.elements.sort;
    var selects = Array.prototype.slice.call(form.querySelectorAll("select[data-filter]"));
    var count = section.querySelector(".count .n");
    var empty = section.querySelector(".empty");

    // Each option shows how many cards it would leave, with the search and the other filters.
    function counts(terms, active) {
      selects.forEach(function (s) {
        var others = active.filter(function (o) { return o !== s; });
        var n = {};
        cards.forEach(function (c) {
          if (matches(c, terms) && others.every(function (o) { return has(c, o, o.value); })) {
            var v = c.d[s.dataset.filter];
            (s.dataset.multi !== undefined ? v.split(" ") : [v]).forEach(function (w) {
              n[w] = (n[w] || 0) + 1;
            });
          }
        });
        Array.prototype.forEach.call(s.options, function (o) {
          if (o.value) o.textContent = o.dataset.label + " (" + (n[o.value] || 0) + ")";
        });
      });
    }

    function apply() {
      var terms = q.value.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
      var active = selects.filter(function (s) { s.classList.toggle("active", !!s.value); return s.value; });
      var shown = 0;
      cards.forEach(function (c) {
        var ok = matches(c, terms) &&
          active.every(function (s) { return has(c, s, s.value); });
        c.el.hidden = !ok;
        if (ok) shown++;
      });
      counts(terms, active);
      var sorted = cards.slice().sort(byKey(sort.value));
      var frag = document.createDocumentFragment();
      sorted.forEach(function (c) { frag.appendChild(c.el); });
      list.appendChild(frag);
      count.textContent = shown;
      empty.hidden = shown !== 0;
    }

    function state() {
      var parts = [];
      if (name !== first) parts.push("family=" + name);
      if (q.value) parts.push("q=" + encodeURIComponent(q.value));
      selects.forEach(function (s) { if (s.value) parts.push(s.name + "=" + encodeURIComponent(s.value)); });
      if (sort.value !== "name") parts.push("sort=" + sort.value);
      return parts;
    }

    function load(st) {
      q.value = st.q || "";
      selects.forEach(function (s) {
        var v = st[s.name] || "";
        s.value = Array.prototype.some.call(s.options, function (o) { return o.value === v; }) ? v : "";
      });
      sort.value = st.sort && sort.querySelector('option[value="' + st.sort + '"]') ? st.sort : "name";
    }

    function reset() {
      q.value = "";
      selects.forEach(function (s) { s.value = ""; });
      sort.value = "name";
      apply(); toHash();
    }

    var timer = 0;
    q.addEventListener("input", function () {
      clearTimeout(timer);
      timer = setTimeout(function () { apply(); toHash(); }, 60);
    });
    form.addEventListener("change", function () { apply(); toHash(); });
    Array.prototype.forEach.call(section.querySelectorAll(".reset"), function (b) {
      b.addEventListener("click", function (ev) { ev.preventDefault(); reset(); q.focus(); });
    });
    // On a narrow screen the filters start folded unless one is set.
    var details = form.querySelector(".filters");
    if (details && window.matchMedia("(max-width: 60rem)").matches &&
        !selects.some(function (s) { return s.value; })) details.open = false;

    return { name: name, section: section, apply: apply, state: state, load: load };
  }

  var families = sections.map(Family);
  var current = families[0];

  function find(name) {
    return families.filter(function (f) { return f.name === name; })[0] || families[0];
  }

  function show(f) {
    current = f;
    families.forEach(function (g) { g.section.hidden = g !== f; });
    switchLinks.forEach(function (a) {
      if (a.dataset.family === f.name) a.setAttribute("aria-current", "true");
      else a.removeAttribute("aria-current");
    });
  }

  function toHash() {
    var parts = current.state();
    var hash = parts.length ? "#" + parts.join("&") : "";
    if (location.hash !== hash) history.replaceState(null, "", hash || location.pathname + location.search);
  }

  // "#arrays" (the switch's own link, also without scripts) or "#family=arrays&vendor=...".
  function fromHash() {
    var raw = location.hash.replace(/^#/, "");
    var st = {};
    raw.split("&").forEach(function (kv) {
      var i = kv.indexOf("=");
      if (i > 0) {
        try { st[kv.slice(0, i)] = decodeURIComponent(kv.slice(i + 1)); } catch (_) { /* malformed: ignore */ }
      }
    });
    var f = find(st.family || (raw.indexOf("=") === -1 ? raw : "") || first);
    show(f);
    f.load(st);
    f.apply();
  }

  switchLinks.forEach(function (a) {
    a.addEventListener("click", function (ev) {
      ev.preventDefault();
      var f = find(a.dataset.family);
      show(f);
      f.apply();
      toHash();
    });
  });
  window.addEventListener("hashchange", fromHash);
  families.forEach(function (f) { f.apply(); });
  fromHash();
})();
