(() => {
  const el = (id) => document.getElementById(id);
  const start = el("start"),
    stop = el("stop"),
    camera = el("camera"),
    info = el("camera-info");
  const form = el("manual"),
    input = el("qr-token"),
    verify = el("verify-token");
  const messages = {
    admitted: ["Checked in", ""],
    duplicate: ["Already checked in", ""],
    invalid: ["Invalid ticket", "Check the code and event."],
    wrong_event: ["Wrong event", "This ticket belongs to a different event."],
    revoked: ["Ticket revoked", "Contact the organizer."],
    unpaid: ["Payment unverified", "A captured payment is required."],
    unconfirmed: ["Registration unconfirmed", "Check booking status."],
    inactive: ["Check-in inactive", "Check the event time and status."],
    network: ["Connection lost", "Entry unknown. Reconnect and scan again."],
    server: [
      "Verification unavailable",
      "Check the server or sign in again. Scan again to confirm entry.",
    ],
    waiting: ["Verifying…", "Waiting for the server."],
  };
  let busy = false,
    reader = null,
    running = false,
    last = "",
    until = 0;
  function display(code, data = {}) {
    const [heading, description] = messages[code];
    el("result").dataset.state = code;
    el("outcome").textContent = heading;
    el("detail").textContent =
      description || [data.name, data.time].join(" · ");
  }
  async function submit(token, automatic = false) {
    if (
      busy ||
      verify.disabled ||
      (automatic && last === token && Date.now() < until)
    )
      return;
    busy = true;
    verify.disabled = true;
    display("waiting");
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 10000);
    try {
      const body = new URLSearchParams({
        token,
        csrf_token: form.elements.csrf_token.value,
      });
      const response = await fetch(form.action, {
        method: "POST",
        body,
        credentials: "same-origin",
        redirect: "error",
        signal: controller.signal,
      });
      if (
        !response.ok ||
        !response.headers.get("content-type")?.includes("application/json")
      ) {
        display("server");
        return;
      }
      const data = await response.json();
      if (
        !Object.hasOwn(messages, data.result) ||
        (["admitted", "duplicate"].includes(data.result) &&
          (!data.time || !data.name))
      ) {
        display("server");
        return;
      }
      display(data.result, data);
    } catch {
      display("network");
    } finally {
      clearTimeout(timer);
      last = token;
      until = Date.now() + 3000;
      busy = false;
      verify.disabled = false;
    }
  }
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    event.stopPropagation();
    const token = input.value.trim();
    input.value = "";
    if (token) submit(token);
  });
  async function halt() {
    if (running) {
      await reader.stop();
      running = false;
    }
    stop.disabled = true;
    start.disabled = false;
    camera.disabled = false;
    info.textContent = "Camera stopped.";
  }
  async function begin() {
    if (!window.isSecureContext) {
      info.textContent =
        "Open this page over HTTPS or localhost. Manual entry remains available.";
      return;
    }
    start.disabled = true;
    camera.disabled = true;
    info.textContent = "Waiting for camera permission…";
    try {
      if (!reader)
        reader = new Html5Qrcode("reader", {
          formatsToSupport: [Html5QrcodeSupportedFormats.QR_CODE],
          verbose: false,
        });
      if (!camera.dataset.loaded) {
        const devices = await Html5Qrcode.getCameras();
        if (!devices.length) throw new Error("No camera");
        camera.replaceChildren();
        for (const device of devices)
          camera.add(
            new Option(
              device.label || "Camera " + (camera.length + 1),
              device.id,
            ),
          );
        camera.value = (
          devices.find((d) => /rear|back|environment/i.test(d.label)) ||
          devices[0]
        ).id;
        camera.dataset.loaded = "1";
      }
      await reader.start(
        camera.value,
        { fps: 10, disableFlip: false },
        (token) => submit(token, true),
      );
      running = true;
      stop.disabled = false;
      camera.disabled = false;
      info.textContent = "Scanning · hold one QR code inside the camera view.";
    } catch (error) {
      start.disabled = false;
      camera.disabled = false;
      info.textContent = /denied|notallowed|permission/i.test(String(error))
        ? "Camera permission denied. Allow camera access in browser settings or use manual entry."
        : "Camera unavailable. Try another camera or use manual entry.";
    }
  }
  start.onclick = begin;
  stop.onclick = () =>
    halt().catch(() => {
      info.textContent = "Unable to stop camera. Close this page.";
    });
  camera.onchange = async () => {
    if (running) {
      await halt();
      await begin();
    }
  };
  window.addEventListener("pagehide", () => {
    if (running) halt().catch(() => {});
  });
})();
