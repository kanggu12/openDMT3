// A mission's form (admin_mission.html): the sheet of songs a stage's song is picked in (a plain list without this), the
// pattern's levels following the song, one effect of each kind, and the numbers of what it needs, each ready once its plate
// is pressed.
(function () {
  "use strict";
  var form = document.querySelector("[data-mission]"), sheet = document.getElementById("song-sheet");
  if (!form || !sheet || typeof sheet.showModal !== "function") { return; }
  form.classList.add("scripted");

  // ---------------------------------------------------------------------------------------------- the songs
  // As the first stage's list has them: every option but the first, which picks none.
  var plates = [].slice.call(form.querySelectorAll("[data-stage]"));
  var songs = [].slice.call(plates[0].querySelector("select").options, 1).map(function (option) {
    return { number: option.value, title: option.textContent, composer: option.dataset.composer || "",
             jacket: option.dataset.jacket !== undefined, levels: option.dataset.levels.split(" ").map(Number) };
  });
  var list = sheet.querySelector(".song-list"), find = sheet.querySelector("input"), none = sheet.querySelector("[data-none]");
  var heading = sheet.querySelector("h2"), current = null;

  function disc(song, size) {
    if (!song || !song.jacket) {
      var ring = document.createElement("span");
      ring.className = "disc none";
      return ring;
    }
    var picture = document.createElement("img");
    picture.className = "disc";
    picture.src = "/jackets/" + song.number + ".png";
    picture.alt = "";
    picture.loading = "lazy";
    picture.width = picture.height = size;
    return picture;
  }
  function text(tag, name, words) {
    var part = document.createElement(tag);
    if (name) { part.className = name; }
    part.textContent = words;
    return part;
  }
  // A song's key in the sheet: its disc, its title and composer, POP's level on each pattern (a dash where it has none).
  var keys = songs.map(function (song) {
    var key = document.createElement("button"), words = document.createElement("span"), levels = document.createElement("span");
    key.type = "button";
    key.className = "song-key";
    words.className = "song-words";
    words.appendChild(text("b", "", song.title));
    words.appendChild(text("span", "", song.composer));
    levels.className = "song-levels";
    song.levels.forEach(function (level) { levels.appendChild(text("i", level ? "" : "no", level || "-")); });
    key.appendChild(disc(song, 40));
    key.appendChild(words);
    key.appendChild(levels);
    key.addEventListener("click", function () { pick(current, song); sheet.close(); });
    list.appendChild(key);
    return { key: key, song: song, said: (song.title + "\n" + song.composer).toLowerCase() };
  });
  function narrow() {
    var words = find.value.trim().toLowerCase(), shown = 0;
    keys.forEach(function (each) {
      each.key.hidden = each.said.indexOf(words) < 0;
      shown += each.key.hidden ? 0 : 1;
    });
    none.hidden = shown > 0;
    list.scrollTop = 0;
  }
  find.addEventListener("input", narrow);
  // Enter in the field picks the first song shown.
  find.addEventListener("keydown", function (event) {
    if (event.key !== "Enter") { return; }
    event.preventDefault();
    var first = keys.filter(function (each) { return !each.key.hidden; })[0];
    if (first && find.value.trim()) { first.key.click(); }
  });
  sheet.querySelector("[data-close]").addEventListener("click", function () { sheet.close(); });
  sheet.addEventListener("click", function (event) { if (event.target === sheet) { sheet.close(); } });

  // ---------------------------------------------------------------------------------------------- a stage
  // The levels of the picked song on the pattern's keys; a pattern it has no chart of cannot be picked.
  function patterns(plate, song) {
    var boxes = [].slice.call(plate.querySelectorAll(".patterns input"));
    boxes.forEach(function (box, at) {
      var level = song ? song.levels[at] : 0;
      box.disabled = Boolean(song) && !level;
      box.parentNode.querySelector("[data-level]").textContent = level ? sheet.dataset.level.replace("0", level) : "-";
    });
    var open = boxes.filter(function (box) { return !box.disabled; });
    if (open.length && !open.some(function (box) { return box.checked; })) { open[0].checked = true; }
  }
  function pick(plate, song) {
    var select = plate.querySelector("select");
    select.value = song.number;
    plate.querySelector(".stage-disc").replaceChildren(disc(song, 96));
    plate.querySelector("[data-title]").textContent = song.title;
    plate.querySelector("[data-composer]").textContent = song.composer;
    plate.querySelector("[data-pick]").textContent = sheet.dataset.change;
    patterns(plate, song);
    // As typing into a field does: what was wrong with it goes.
    select.dispatchEvent(new Event("input", { bubbles: true }));
  }
  plates.forEach(function (plate) {
    var key = plate.querySelector("[data-pick]"), select = plate.querySelector("select");
    key.hidden = false;
    key.addEventListener("click", function () {
      current = plate;
      heading.textContent = plate.querySelector("legend").textContent;
      find.value = "";
      narrow();
      sheet.showModal();
      keys.forEach(function (each) {
        var on = each.song.number === select.value;
        each.key.setAttribute("aria-pressed", on ? "true" : "false");
        if (on) { each.key.scrollIntoView({ block: "center" }); }
      });
      find.focus();
    });
    // The list itself is not drawn: what is wrong with it is put right at the key.
    select.addEventListener("focus", function () { key.focus(); });
    // One effect of a kind at most: another takes the first one's place.
    plate.querySelectorAll("[data-one]").forEach(function (kind) {
      kind.addEventListener("change", function (event) {
        kind.querySelectorAll("input").forEach(function (box) { if (box !== event.target) { box.checked = false; } });
      });
    });
  });

  // ------------------------------------------------------------------------------------------ what it needs
  var needs = form.querySelector("[data-needs]"), most = Number(needs.dataset.most || 99);
  var missing = form.querySelector("[data-needs-missing]");
  function ready() {
    var boxes = [].slice.call(needs.querySelectorAll("[type=checkbox]"));
    var on = boxes.filter(function (box) { return box.checked; }).length;
    boxes.forEach(function (box) {
      var value = box.closest(".need-plate").querySelector(".need-value");
      if (value) { value.disabled = !box.checked; }
      // As many as the game has lines for: the others wait.
      box.disabled = !box.checked && on >= most;
    });
    if (on) { missing.hidden = true; }
    return on;
  }
  needs.addEventListener("change", function (event) {
    if (event.target.type !== "checkbox") { return; }
    ready();
    var value = event.target.closest(".need-plate").querySelector(".need-value");
    if (event.target.checked && value) { value.focus(); value.select(); }
  });
  ready();
  // Before site.js checks the fields: one thing needed at least.
  form.addEventListener("submit", function (event) {
    if (ready()) { return; }
    event.preventDefault();
    missing.hidden = false;
    missing.scrollIntoView({ block: "center" });
    form.classList.remove("is-sent");
    form.querySelectorAll("[aria-busy]").forEach(function (button) { button.removeAttribute("aria-busy"); });
  });
}());
