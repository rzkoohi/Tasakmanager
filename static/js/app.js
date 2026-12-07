/* Shared UI behaviour: theme toggle + confirm dialogs. No external deps. */
(function () {
  "use strict";

  // Theme: server renders data-theme from cookie; toggle just flips it.
  var btn = document.getElementById("theme-toggle");
  if (btn) {
    btn.addEventListener("click", function () {
      var html = document.documentElement;
      var next = html.getAttribute("data-theme") === "dark" ? "light" : "dark";
      html.setAttribute("data-theme", next);
      document.cookie = "theme=" + next + ";path=/;max-age=31536000;samesite=Lax";
    });
  }

  // AI report button: fetch-based submit (page never navigates),
  // spinner while generating, then a success state that auto-resets in 10s.
  var repForm = document.getElementById("report-form");
  if (repForm) {
    repForm.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var b = document.getElementById("report-btn");
      if (!b || b.disabled) return;
      var original = b.innerHTML;
      b.disabled = true;
      b.innerHTML = '<span class="spinner"></span> ' +
        (b.getAttribute("data-working") || "…");
      fetch(repForm.action, {
        method: "POST",
        body: new FormData(repForm),
        credentials: "same-origin"
      }).then(function (resp) {
        if (!resp.ok) throw new Error(resp.status);
        var cd = resp.headers.get("Content-Disposition") || "";
        var m = cd.match(/filename=([^;]+)/);
        var fname = m ? decodeURIComponent(m[1].replace(/"/g, "").trim())
                      : "report.zip";
        return resp.blob().then(function (blob) {
          var a = document.createElement("a");
          a.href = URL.createObjectURL(blob);
          a.download = fname;
          document.body.appendChild(a);
          a.click();
          setTimeout(function () {
            URL.revokeObjectURL(a.href);
            a.remove();
          }, 4000);
        });
      }).then(function () {
        b.innerHTML = '✅ ' + (b.getAttribute("data-done") || "");
        b.classList.add("btn-done");
        setTimeout(function () {
          b.innerHTML = original;
          b.classList.remove("btn-done");
          b.disabled = false;
        }, 10000);
      }).catch(function () {
        b.innerHTML = '⚠️ ' + (b.getAttribute("data-error") || "");
        b.classList.add("btn-error");
        setTimeout(function () {
          b.innerHTML = original;
          b.classList.remove("btn-error");
          b.disabled = false;
        }, 10000);
      });
    });
  }

  // Confirm dialogs for destructive actions (works in RTL, any language).
  document.addEventListener("submit", function (ev) {
    var form = ev.target;
    if (!form || !form.getAttribute) return;
    if (form.hasAttribute("onsubmit")) return; // inline handler already deals with it
    var msg = form.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) {
      ev.preventDefault();
    }
  }, true);
})();
