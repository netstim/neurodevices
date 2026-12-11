// Device page: the 3D view loads on request; turntables play while in view unless motion is reduced.
(function () {
  "use strict";
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Turntables: nothing loads until the video nears the screen; then it plays while in view.
  // Readers who reduce motion get the first frame as a still.
  var videos = Array.prototype.slice.call(document.querySelectorAll("video.turntable"));
  function load(v) {
    if (v.dataset.loaded) return;
    v.dataset.loaded = "1";
    v.poster = v.dataset.poster;
    if (!reduce) { v.src = v.dataset.src; }
  }
  if ("IntersectionObserver" in window) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        var v = en.target;
        if (en.isIntersecting) {
          load(v);
          if (!reduce && v.offsetParent !== null) {
            var p = v.play();
            if (p && p.catch) p.catch(function () { /* autoplay refused: the still stays */ });
          }
        } else if (v.dataset.loaded) {
          v.pause();
        }
      });
    }, { rootMargin: "200px 0px", threshold: 0 });
    videos.forEach(function (v) { io.observe(v); });
  } else {
    videos.forEach(load);
  }

  // Gallery: a picture opens full size in a dialog; without one the link opens the file.
  var dialog = document.querySelector("dialog.lightbox");
  if (dialog && typeof dialog.showModal === "function") {
    var big = dialog.querySelector("img");
    var caption = dialog.querySelector(".lightbox-caption");
    Array.prototype.forEach.call(document.querySelectorAll("a.zoom"), function (a) {
      a.addEventListener("click", function (ev) {
        ev.preventDefault();
        var img = a.querySelector("img");
        big.src = a.getAttribute("href");
        big.alt = img ? img.alt : "";
        // A coil's picture keeps its caption (a schematic, not a field model) full size too.
        if (caption) {
          caption.textContent = a.dataset.caption || "";
          caption.hidden = !a.dataset.caption;
        }
        dialog.showModal();
      });
    });
    dialog.addEventListener("click", function (ev) {
      if (ev.target === dialog || ev.target === big) dialog.close();
    });
    dialog.addEventListener("close", function () { big.removeAttribute("src"); });
  }

  var box = document.querySelector(".viewer");
  if (!box) return;
  var button = box.querySelector(".load-3d");
  var note = box.querySelector(".small");

  function say(text) { note.textContent = text; }

  function show() {
    var Viewer = window.customElements && customElements.get("model-viewer");
    if (Viewer) {
      // The bundle names remote decoders for compressed glTF; the models use none. Keep any
      // request on this site.
      var local = box.dataset.script.replace(/[^/]*$/, "decoders/");
      ["dracoDecoderLocation", "ktx2TranscoderLocation"]
        .forEach(function (k) { try { Viewer[k] = local; } catch (_) { /* older viewer: no such setter */ } });
    }
    var mv = document.createElement("model-viewer");
    mv.setAttribute("src", box.dataset.glb);
    mv.setAttribute("alt", box.dataset.alt);
    mv.setAttribute("camera-controls", "");
    mv.setAttribute("touch-action", "pan-y");
    mv.setAttribute("interaction-prompt", "none");
    mv.setAttribute("shadow-intensity", "0.6");
    mv.setAttribute("exposure", "1.05");
    // Target and orbit in metres, the GLB's unit: "x y z" and "theta phi radius".
    mv.setAttribute("camera-target", box.dataset.target);
    mv.setAttribute("camera-orbit", box.dataset.orbit);
    mv.setAttribute("min-camera-orbit", "auto auto 0.002m");
    mv.setAttribute("field-of-view", "30deg");
    mv.addEventListener("error", function () { say("The model could not be loaded."); });
    button.remove();
    box.classList.add("loaded");
    box.insertBefore(mv, note);
    say("Drag to turn, scroll or pinch to zoom, right-drag or two fingers to move.");
  }

  button.addEventListener("click", function () {
    if (location.protocol === "file:") {
      say("The 3D view needs the site served over HTTP (for example: python -m http.server in the site folder); browsers do not let a page read the model from a file. The GLB is in the downloads.");
      return;
    }
    if (window.customElements && customElements.get("model-viewer")) { show(); return; }
    button.disabled = true;
    say("Loading the viewer…");
    var s = document.createElement("script");
    s.src = box.dataset.script;
    s.onload = show;
    s.onerror = function () { button.disabled = false; say("The viewer could not be loaded."); };
    document.head.appendChild(s);
  });
})();
