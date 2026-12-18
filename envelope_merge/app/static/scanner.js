"use strict";
// Data Matrix scanning with zxing-wasm (camera loop and photo), the same approach as the Caliper scanner.
// Hits are {bytes, text, b64}. The camera needs HTTPS or localhost.
const Scanner = (() => {
  let zx = null, stream = null, gen = 0, busy = false, last = "", lastAt = 0;
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const b64 = bytes => { let s = ""; for (let i = 0; i < bytes.length; i += 8192) s += String.fromCharCode(...bytes.subarray(i, i + 8192)); return btoa(s); };
  const OPTS = { formats: ["DataMatrix"], tryRotate: true, tryInvert: true, tryDownscale: true, maxNumberOfSymbols: 1 };
  const hitOf = list => { const r = list.find(x => x.isValid && !x.error); return r && { bytes: r.bytes, text: r.text, b64: b64(r.bytes) }; };

  async function load() {
    if (!zx) {
      await new Promise((ok, no) => { const s = document.createElement("script"); s.src = "vendor/zxing-reader.js"; s.onload = ok; s.onerror = () => no(new Error("Could not load the decoder")); document.head.append(s); });
      ZXingWASM.prepareZXingModule({ overrides: { locateFile: (p, prefix) => p.endsWith(".wasm") ? "vendor/zxing_reader.wasm" : prefix + p }, fireImmediately: true });
      zx = ZXingWASM;
    }
    return zx;
  }
  function pixels(src, w, h, max, cv) {
    const scale = Math.max(1, Math.max(w, h) / max);
    cv.width = Math.round(w / scale); cv.height = Math.round(h / scale);
    const ctx = cv.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(src, 0, 0, cv.width, cv.height);
    return ctx.getImageData(0, 0, cv.width, cv.height);
  }

  function stop(video) {
    gen++;
    stream?.getTracks().forEach(t => t.stop()); stream = null;
    if (video) { video.style.display = "none"; video.srcObject = null; }
  }

  /** Start the camera in `video` and call `await onHit(hit)` for every symbol found (the same one is reported again only after
   *  it has been out of view for 4 s). Resolves once the camera runs; later failures go to onError. */
  async function start(video, onHit, onError) {
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) throw new Error("The camera needs a secure (HTTPS) page. Use a photo instead.");
    stop(video);
    const my = ++gen;
    await load();
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1080 } } });
    } catch (e) { throw new Error(e.name === "NotAllowedError" ? "Camera permission is off. Use a photo instead." : (e.message || "The camera did not start.")); }
    if (my !== gen) { stream.getTracks().forEach(t => t.stop()); return; }
    video.srcObject = stream; await video.play(); video.style.display = "block";
    (async () => {
      const cv = document.createElement("canvas");
      try {
        while (my === gen) {
          if (document.hidden || busy || video.videoWidth < 2) { await sleep(150); continue; }
          const hit = hitOf(await zx.readBarcodes(pixels(video, video.videoWidth, video.videoHeight, 960, cv), { ...OPTS, tryHarder: false }));
          if (my !== gen) return;
          if (hit) {
            if (hit.b64 === last && Date.now() - lastAt < 4000) lastAt = Date.now();      // still the same envelope
            else { busy = true; last = hit.b64; lastAt = Date.now(); try { await onHit(hit); } finally { busy = false; } }
          }
          await sleep(60);
        }
      } catch (e) { if (my === gen) { stop(video); onError?.(e); } }
    })();
  }

  /** Read one photo. -> hit, or null when there is no Data Matrix in it. */
  async function fromPhoto(file) {
    await load();
    const bmp = await createImageBitmap(file);
    const img = pixels(bmp, bmp.width, bmp.height, 1800, document.createElement("canvas"));
    return hitOf(await zx.readBarcodes(img, { ...OPTS, tryHarder: true, tryDenoise: true })) || null;
  }

  return { start, stop, fromPhoto, forget() { last = ""; } };
})();
