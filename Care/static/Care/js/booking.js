// Live slot availability: when the date changes, ask the server which times are free
// and draw them as buttons. The chosen time goes into the hidden "time" field.
(function () {
  var picker = document.getElementById("slot-picker");
  var dateInput = document.getElementById("id_date");
  var timeInput = document.getElementById("id_time");
  if (!picker || !dateInput || !timeInput) { return; }

  var url = picker.dataset.url;
  var exclude = picker.dataset.exclude;
  var requestId = 0;

  function message(text, cls) {
    picker.innerHTML = "";
    var p = document.createElement("p");
    p.className = cls || "muted";
    p.textContent = text;
    picker.appendChild(p);
  }

  function select(button) {
    picker.querySelectorAll(".slot").forEach(function (b) { b.setAttribute("aria-pressed", "false"); });
    button.setAttribute("aria-pressed", "true");
    timeInput.value = button.dataset.time;
  }

  function draw(data) {
    if (!data.slots.length) {
      timeInput.value = "";
      message(data.message || "No times are available on this date.", "error");
      return;
    }
    picker.innerHTML = "";
    var summary = document.createElement("p");
    summary.className = "slot-summary";
    summary.textContent = data.free + " of " + data.slots.length + " times free";
    picker.appendChild(summary);

    var grid = document.createElement("div");
    grid.className = "slot-grid";
    var stillValid = false;
    data.slots.forEach(function (slot) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "slot";
      b.textContent = slot.time;
      b.dataset.time = slot.time;
      b.disabled = !slot.available;
      b.setAttribute("aria-pressed", "false");
      b.setAttribute("aria-label", slot.time + (slot.available ? ", free" : ", taken"));
      if (slot.available) { b.addEventListener("click", function () { select(b); }); }
      if (slot.available && slot.time === timeInput.value) { stillValid = true; select(b); }
      grid.appendChild(b);
    });
    if (!stillValid) { timeInput.value = ""; }
    picker.appendChild(grid);
  }

  function load() {
    if (!dateInput.value) { message("Choose a date to see the free times."); return; }
    var id = ++requestId;
    message("Checking free times…", "loading");
    var query = "?date=" + encodeURIComponent(dateInput.value) + (exclude ? "&exclude=" + exclude : "");
    fetch(url + query, { headers: { "Accept": "application/json" } })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, body: j }; }); })
      .then(function (res) {
        if (id !== requestId) { return; }           // a newer request replaced this one
        if (!res.ok) { message(res.body.error || "Could not load times.", "error"); return; }
        draw(res.body);
      })
      .catch(function () { if (id === requestId) { message("Could not load times. Check your connection and try again.", "error"); } });
  }

  dateInput.addEventListener("change", function () { timeInput.value = ""; load(); });
  if (dateInput.value) { load(); }  // re-draw after a validation error or when rescheduling
})();
