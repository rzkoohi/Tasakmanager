/* Admin dashboard charts: filterable, 3 stacked rows.
   Row 1: timeseries of tasks per person (multi-line SVG)
   Row 2: tasks per member (horizontal bars)
   Row 3: status distribution (donut)
   Filters (person / status / time range) re-fetch /admin/charts-data (JSON).
   No external libraries — CSP 'self' only. */
(function () {
  "use strict";
  var root = document.getElementById("admin-charts");
  if (!root) return;

  var endpoint = root.getAttribute("data-endpoint");
  var totalLabel = root.getAttribute("data-total-label") || "";
  var emptyMsg = root.getAttribute("data-empty") || "";
  var seriesBox = document.getElementById("chart-series");
  var membersBox = document.getElementById("chart-members");
  var statusBox = document.getElementById("chart-status");
  var personSel = document.getElementById("cf-person");
  var statusSel = document.getElementById("cf-status");
  var pills = root.querySelectorAll(".pill");

  var state = { person: "", status: "", range: "7d" };
  var SVGNS = "http://www.w3.org/2000/svg";

  function el(tag, attrs, parent) {
    var n = document.createElement(tag);
    for (var k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }
  function svgEl(tag, attrs) {
    var n = document.createElementNS(SVGNS, tag);
    for (var k in attrs) n.setAttribute(k, attrs[k]);
    return n;
  }

  /* Shared floating tooltip (HTML, follows the mouse) */
  var tip = el("div", { "class": "chart-tip", role: "tooltip" });
  tip.style.display = "none";
  document.body.appendChild(tip);
  function showTip(html, x, y) {
    tip.innerHTML = html;
    tip.style.display = "block";
    var pad = 14, w = tip.offsetWidth, h = tip.offsetHeight;
    var left = x + pad, top = y - h - 8;
    if (left + w > window.innerWidth - 8) left = x - w - pad;
    if (top < 8) top = y + 18;
    tip.style.left = left + "px";
    tip.style.top = top + "px";
  }
  function hideTip() { tip.style.display = "none"; }
  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[c];
    });
  }

  function clear(box) { box.innerHTML = ""; box.classList.remove("chart-loading"); }
  function showEmpty(box) {
    clear(box);
    var p = el("p", { "class": "muted", style: "text-align:center;margin:1rem 0" });
    p.textContent = emptyMsg;
    box.appendChild(p);
  }

  /* ---------------- Row 1: multi-line timeseries with hover tooltip ---------------- */
  function renderSeries(data) {
    clear(seriesBox);
    var labels = data.buckets, series = data.series;
    var hasData = series.some(function (s) { return s.values.some(function (v) { return v > 0; }); });
    if (!hasData) { showEmpty(seriesBox); return; }

    var W = 900, H = 280, padL = 34, padR = 14, padT = 14, padB = 34;
    var svg = svgEl("svg", { viewBox: "0 0 " + W + " " + H, "class": "series-svg", role: "img" });
    svg.style.direction = "ltr"; // time axis always flows left->right

    var maxV = 1;
    series.forEach(function (s) { s.values.forEach(function (v) { if (v > maxV) maxV = v; }); });
    data.total.forEach(function (v) { if (v > maxV) maxV = v; });

    var n = labels.length;
    function X(i) { return padL + (W - padL - padR) * (n === 1 ? 0.5 : i / (n - 1)); }
    function Y(v) { return H - padB - (H - padT - padB) * (v / maxV); }

    // grid + y labels
    for (var g = 0; g <= 4; g++) {
      var gv = Math.round(maxV * g / 4);
      var gy = Y(gv);
      svg.appendChild(svgEl("line", { x1: padL, x2: W - padR, y1: gy, y2: gy, "class": "trend-grid" }));
      var yt = svgEl("text", { x: padL - 6, y: gy + 4, "text-anchor": "end", "class": "axis-label" });
      yt.textContent = gv;
      svg.appendChild(yt);
    }
    // x labels (sparse, full date labels)
    var step = Math.max(1, Math.ceil(n / 8));
    for (var i = 0; i < n; i += step) {
      var xt = svgEl("text", { x: X(i), y: H - 10, "text-anchor": "middle", "class": "axis-label axis-date" });
      xt.textContent = labels[i];
      svg.appendChild(xt);
    }
    // area fill under the first (strongest) series - AlphaWave style
    if (series.length) {
      var s0 = series[0];
      var areaD = "M" + X(0).toFixed(1) + " " + Y(0).toFixed(1);
      s0.values.forEach(function (v, i) {
        areaD += " L" + X(i).toFixed(1) + " " + Y(v).toFixed(1);
      });
      areaD += " L" + X(n - 1).toFixed(1) + " " + Y(0).toFixed(1) + " Z";
      var grad = svgEl("linearGradient", { id: "seriesAreaGrad", x1: "0", y1: "0", x2: "0", y2: "1" });
      var st1 = svgEl("stop", { offset: "0%", "stop-color": s0.color, "stop-opacity": "0.22" });
      var st2 = svgEl("stop", { offset: "100%", "stop-color": s0.color, "stop-opacity": "0.02" });
      grad.appendChild(st1); grad.appendChild(st2);
      var defs = svgEl("defs", {});
      defs.appendChild(grad);
      svg.appendChild(defs);
      svg.appendChild(svgEl("path", { d: areaD, fill: "url(#seriesAreaGrad)", stroke: "none" }));
    }
    // series lines + dots
    series.forEach(function (s) {
      var d = "";
      s.values.forEach(function (v, i) {
        d += (i === 0 ? "M" : "L") + X(i).toFixed(1) + " " + Y(v).toFixed(1);
      });
      svg.appendChild(svgEl("path", { d: d, fill: "none", stroke: s.color, "stroke-width": "2.5", "stroke-linecap": "round", "stroke-linejoin": "round" }));
      s.values.forEach(function (v, i) {
        if (n > 40 && i % 2) return;
        svg.appendChild(svgEl("circle", { cx: X(i), cy: Y(v), r: 3, fill: s.color }));
      });
    });
    // total line (dashed)
    if (series.length > 1) {
      var dt = "";
      data.total.forEach(function (v, i) {
        dt += (i === 0 ? "M" : "L") + X(i).toFixed(1) + " " + Y(v).toFixed(1);
      });
      svg.appendChild(svgEl("path", { d: dt, fill: "none", stroke: "var(--muted)", "stroke-width": "1.8", "stroke-dasharray": "6 5", opacity: ".7" }));
    }

    // hover crosshair + highlight dots
    var cross = svgEl("line", { y1: padT, y2: H - padB, "class": "trend-cross" });
    cross.style.display = "none";
    svg.appendChild(cross);
    var hiDots = [];
    series.forEach(function () {
      var c = svgEl("circle", { r: 5, "class": "trend-hi" });
      c.style.display = "none";
      svg.appendChild(c);
      hiDots.push(c);
    });

    // invisible overlay rect captures mouse movement
    var overlay = svgEl("rect", { x: padL, y: padT, width: W - padL - padR, height: H - padT - padB, fill: "transparent" });
    svg.appendChild(overlay);

    function idxFromEvent(ev) {
      var rect = svg.getBoundingClientRect();
      var sx = (ev.clientX - rect.left) * (W / rect.width);
      var i = Math.round((sx - padL) / ((W - padL - padR) / Math.max(1, n - 1)));
      return Math.max(0, Math.min(n - 1, i));
    }
    function tipHtml(i) {
      var html = '<div class="tip-date">' + esc(labels[i]) + '</div>';
      series.forEach(function (s) {
        html += '<div class="tip-row"><span class="legend-dot" style="background:' + s.color + '"></span>' +
          '<span dir="auto">' + esc(s.name) + '</span><b>' + s.values[i] + '</b></div>';
      });
      if (series.length > 1) {
        html += '<div class="tip-row tip-total"><span class="legend-dot" style="background:var(--muted);opacity:.6"></span>' +
          '<span>' + esc(totalLabel) + '</span><b>' + data.total[i] + '</b></div>';
      }
      return html;
    }
    overlay.addEventListener("mousemove", function (ev) {
      var i = idxFromEvent(ev);
      cross.setAttribute("x1", X(i));
      cross.setAttribute("x2", X(i));
      cross.style.display = "";
      series.forEach(function (s, k) {
        hiDots[k].setAttribute("cx", X(i));
        hiDots[k].setAttribute("cy", Y(s.values[i]));
        hiDots[k].setAttribute("fill", s.color);
        hiDots[k].style.display = "";
      });
      showTip(tipHtml(i), ev.clientX, ev.clientY);
    });
    overlay.addEventListener("mouseleave", function () {
      cross.style.display = "none";
      hiDots.forEach(function (c) { c.style.display = "none"; });
      hideTip();
    });

    seriesBox.appendChild(svg);

    // legend
    var legend = el("div", { "class": "chart-legend" }, seriesBox);
    series.forEach(function (s) {
      var item = el("div", { "class": "legend-item" }, legend);
      el("span", { "class": "legend-dot", style: "background:" + s.color }, item);
      el("span", { "class": "legend-label", dir: "auto" }, item).textContent = s.name;
    });
    if (series.length > 1) {
      var item = el("div", { "class": "legend-item" }, legend);
      el("span", { "class": "legend-dot", style: "background:var(--muted);opacity:.6" }, item);
      el("span", { "class": "legend-label" }, item).textContent = totalLabel;
    }
  }

  /* ---------------- Row 2: horizontal bars ---------------- */
  function renderBars(data) {
    clear(membersBox);
    var rows = data.members.filter(function (r) { return r.count > 0 || data.members.length <= 12; });
    if (!rows.length) { showEmpty(membersBox); return; }
    var max = 1;
    rows.forEach(function (r) { if (r.count > max) max = r.count; });
    rows.forEach(function (r, i) {
      var row = el("div", { "class": "hbar-row" }, membersBox);
      el("span", { "class": "hbar-name", dir: "auto" }, row).textContent = r.name;
      var track = el("div", { "class": "hbar-track" }, row);
      var fill = el("div", {
        "class": "hbar-fill",
        style: "width:" + Math.max(2, Math.round(r.count / max * 100)) + "%;animation-delay:" + (i * 0.05) + "s"
      }, track);
      el("span", { "class": "hbar-count" }, row).textContent = r.count;
      var pct = Math.round(r.count / max * 100);
      function barTip(ev) {
        showTip('<div class="tip-date" dir="auto">' + esc(r.name) + '</div>' +
          '<div class="tip-row"><span>' + esc(root.getAttribute("data-total-label") || "") + '</span><b>' + r.count + '</b></div>',
          ev.clientX, ev.clientY);
      }
      [row, fill].forEach(function (node) {
        node.addEventListener("mousemove", barTip);
        node.addEventListener("mouseleave", hideTip);
      });
    });
  }

  /* ---------------- Row 3: donut ---------------- */
  function renderDonut(data) {
    clear(statusBox);
    var slices = data.status;
    var total = slices.reduce(function (a, s) { return a + s.value; }, 0);
    var wrap = el("div", { "class": "donut-wrap" }, statusBox);
    var size = 190, r = 68, cx = size / 2, cy = size / 2, C = 2 * Math.PI * r;
    var svg = svgEl("svg", { viewBox: "0 0 " + size + " " + size, "class": "donut-svg", role: "img" });
    if (total === 0) {
      svg.appendChild(svgEl("circle", { cx: cx, cy: cy, r: r, fill: "none", stroke: "var(--border)", "stroke-width": "22" }));
    } else {
      var offset = 0;
      slices.forEach(function (s, i) {
        if (!s.value) return;
        var frac = s.value / total;
        var c = svgEl("circle", {
          cx: cx, cy: cy, r: r, fill: "none", stroke: s.color, "stroke-width": "22",
          "stroke-dasharray": (frac * C) + " " + C,
          "stroke-dashoffset": String(-offset * C),
          transform: "rotate(-90 " + cx + " " + cy + ")",
          "class": "donut-seg"
        });
        c.style.animationDelay = (i * 0.1) + "s";
        (function (seg, sl) {
          seg.addEventListener("mousemove", function (ev) {
            showTip('<div class="tip-date" dir="auto">' + esc(sl.label) + '</div>' +
              '<div class="tip-row"><span class="legend-dot" style="background:' + sl.color + '"></span>' +
              '<span>' + esc(totalLabel) + '</span><b>' + sl.value +
              ' (' + Math.round(sl.value / total * 100) + '%)</b></div>',
              ev.clientX, ev.clientY);
          });
          seg.addEventListener("mouseleave", hideTip);
        })(c, s);
        svg.appendChild(c);
        offset += frac;
      });
    }
    var num = svgEl("text", { x: cx, y: cy - 2, "text-anchor": "middle", "class": "donut-num" });
    num.textContent = total;
    var sub = svgEl("text", { x: cx, y: cy + 20, "text-anchor": "middle", "class": "donut-sub" });
    sub.textContent = totalLabel;
    svg.appendChild(num); svg.appendChild(sub);
    wrap.appendChild(svg);

    var legend = el("div", { "class": "chart-legend" }, wrap);
    slices.forEach(function (s) {
      var item = el("div", { "class": "legend-item" }, legend);
      el("span", { "class": "legend-dot", style: "background:" + s.color }, item);
      el("span", { "class": "legend-label" }, item).textContent = s.label;
      el("span", { "class": "legend-value" }, item).textContent = s.value;
    });
  }

  /* ---------------- loading + fetch ---------------- */
  function setLoading() {
    [seriesBox, membersBox, statusBox].forEach(function (b) {
      b.innerHTML = "";
      b.classList.add("chart-loading");
      b.textContent = root.getAttribute("data-loading") || "…";
    });
  }

  function load() {
    setLoading();
    var url = endpoint + "?person=" + encodeURIComponent(state.person) +
      "&status=" + encodeURIComponent(state.status) +
      "&range=" + encodeURIComponent(state.range);
    fetch(url, { headers: { "Accept": "application/json" } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (data) {
        renderSeries(data);
        renderBars(data);
        renderDonut(data);
      })
      .catch(function () {
        [seriesBox, membersBox, statusBox].forEach(showEmpty);
      });
  }

  /* ---------------- filter wiring ---------------- */
  if (personSel) personSel.addEventListener("change", function () { state.person = this.value; load(); });
  if (statusSel) statusSel.addEventListener("change", function () { state.status = this.value; load(); });
  Array.prototype.forEach.call(pills, function (p) {
    p.addEventListener("click", function () {
      Array.prototype.forEach.call(pills, function (x) { x.classList.remove("active"); });
      p.classList.add("active");
      state.range = p.getAttribute("data-range");
      load();
    });
  });

  load(); // initial: defaults are all + all + 7d (matches server-rendered pills)
})();
