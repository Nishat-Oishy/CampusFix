// CampusFix front-end helpers. The site works without JavaScript; this only
// makes it smoother (live duplicate check, password toggle, confirmations).
(function () {
  "use strict";

  // Draw the progress route once the page has loaded.
  document.querySelectorAll("[data-route]").forEach(function (route) {
    requestAnimationFrame(function () {
      requestAnimationFrame(function () { route.classList.add("drawn"); });
    });
  });

  // Ask before actions that cannot be undone.
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (!window.confirm(form.dataset.confirm)) event.preventDefault();
    });
  });

  // Show or hide a password.
  document.querySelectorAll("[data-toggle-password]").forEach(function (button) {
    button.addEventListener("click", function () {
      var input = document.getElementById(button.dataset.togglePassword);
      var showing = input.type === "text";
      input.type = showing ? "password" : "text";
      button.setAttribute("aria-label", showing ? "Show password" : "Hide password");
      button.innerHTML = showing ? '<i class="bi bi-eye"></i>' : '<i class="bi bi-eye-slash"></i>';
    });
  });

  // Login page: keep the button text and the register link in step with the chosen tab.
  var loginForm = document.querySelector("[data-login-form]");
  if (loginForm) {
    var names = { student: "Student", department: "Department", admin: "Admin" };
    loginForm.querySelectorAll("input[name=role]").forEach(function (radio) {
      radio.addEventListener("change", function () {
        loginForm.querySelector("[data-login-button]").textContent = "Log in as " + names[radio.value];
        document.querySelector("[data-student-only]").hidden = radio.value !== "student";
        document.querySelector("[data-staff-only]").hidden = radio.value === "student";
      });
    });
  }

  // Report form: look for open reports at the same building, floor and room.
  var reportForm = document.querySelector("[data-report-form]");
  if (!reportForm) return;

  var box = reportForm.querySelector("[data-similar-box]");
  var confirmNew = reportForm.querySelector("[data-confirm-new]");
  var timer = null;
  var lastQuery = "";

  function value(name) {
    var field = reportForm.elements[name];
    return field ? field.value.trim() : "";
  }

  function selectedCategory() {
    var checked = reportForm.querySelector("input[name=category_id]:checked");
    return checked ? Number(checked.value) : null;
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function statusPill(status) {
    var cls = { "Waiting": "waiting", "On Work": "onwork", "Completed": "done" }[status] || "waiting";
    return el("span", "cf-status " + cls, status);
  }

  function categoryTag(name) {
    var cls = { "IT Support": "it", "Maintenance": "maint", "Cleaning": "clean" }[name] || "other";
    return el("span", "cf-cat " + cls, name);
  }

  function render(reports) {
    box.replaceChildren();
    if (!reports.length) {
      confirmNew.value = "";
      return;
    }
    // The student has seen the list, so the server does not need to ask again.
    confirmNew.value = "1";

    var wrap = el("div", "cf-similar");
    var heading = el("h2");
    heading.append(el("i", "bi bi-signpost-split"), " Open reports at this location");
    wrap.append(heading);
    wrap.append(el("p", "mb-0", "If one of these is your problem, join it. You will see its updates and the department will know more students are affected."));

    var list = el("ul");
    var category = selectedCategory();
    reports.forEach(function (report) {
      var item = el("li", report.category_id === category ? "same" : "");
      var info = el("div");
      var top = el("div", "d-flex flex-wrap gap-2 align-items-center");
      top.append(el("span", "cf-tag", report.code), el("strong", "", report.title));
      var meta = el("div", "d-flex flex-wrap gap-3 mt-1 small");
      var people = el("span", "cf-affected" + (report.affected > 1 ? " many" : ""),
        report.affected + (report.affected === 1 ? " student" : " students"));
      meta.append(categoryTag(report.category), statusPill(report.status), people);
      info.append(top, el("p", "cf-summary", report.summary), meta);

      var action;
      if (report.tracking) {
        action = el("a", "btn btn-sm btn-outline-ink", "You follow this");
        action.href = report.detail_url;
      } else {
        action = el("button", "btn btn-sm btn-ink", "Join this report");
        action.type = "submit";
        action.formNoValidate = true;
        action.setAttribute("formaction", report.follow_url);
      }
      item.append(info, action);
      list.append(item);
    });
    wrap.append(list);
    wrap.append(el("p", "mt-3 mb-0 small cf-muted", "Different problem? Finish the form below and submit it as a new report."));
    box.append(wrap);
  }

  function check() {
    var building = value("building"), floor = value("floor"), room = value("room");
    if (!building || !floor || !room) return;
    var query = new URLSearchParams({ building: building, floor: floor, room: room }).toString();
    if (query === lastQuery) return;
    lastQuery = query;
    fetch(reportForm.dataset.similarUrl + "?" + query, { headers: { "Accept": "application/json" } })
      .then(function (response) { return response.ok ? response.json() : []; })
      .then(render)
      .catch(function () { /* the server still checks when the form is submitted */ });
  }

  reportForm.querySelectorAll("[data-location]").forEach(function (field) {
    field.addEventListener("input", function () {
      clearTimeout(timer);
      timer = setTimeout(check, 450);
    });
    field.addEventListener("change", check);
  });
  reportForm.querySelectorAll("input[name=category_id]").forEach(function (radio) {
    radio.addEventListener("change", function () { lastQuery = ""; check(); });
  });
})();
