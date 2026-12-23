// Use Node's built-in test runner. Replace only browser/device boundaries.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const source = fs.readFileSync("tide/static/scanner.js", "utf8");
function boot({ getCameras, fetch, secure = true } = {}) {
  const nodes = {};
  const element = (id) =>
    (nodes[id] ??= {
      dataset: {},
      disabled: false,
      elements: { csrf_token: { value: "csrf" } },
      addEventListener(k, fn) {
        this[k] = fn;
      },
      replaceChildren() {},
      add() {},
    });
  const calls = [];
  class Reader {
    static getCameras =
      getCameras ||
      (async () => [
        { label: "Front", id: "1" },
        { label: "Back", id: "2" },
      ]);
    async start(id, opts, cb) {
      calls.push(id);
      nodes.scan = cb;
    }
    async stop() {
      calls.push("stop");
    }
  }
  vm.runInNewContext(source, {
    document: { getElementById: element },
    window: { isSecureContext: secure, addEventListener() {} },
    Html5Qrcode: Reader,
    Html5QrcodeSupportedFormats: { QR_CODE: 0 },
    Option: class {},
    fetch,
    AbortController,
    setTimeout,
    clearTimeout,
    URLSearchParams,
  });
  return { nodes, calls };
}
test("denied permission leaves manual control enabled", async () => {
  const { nodes } = boot({
    getCameras: async () => {
      throw Error("NotAllowedError");
    },
  });
  await nodes.start.onclick();
  assert.match(nodes["camera-info"].textContent, /permission denied/);
  assert.equal(nodes["verify-token"].disabled, false);
});
test("requires a secure camera context", async () => {
  const { nodes, calls } = boot({ secure: false });
  await nodes.start.onclick();
  assert.match(nodes["camera-info"].textContent, /HTTPS/);
  assert.deepEqual(calls, []);
});
test("rear selection, camera change and stop", async () => {
  const { nodes, calls } = boot();
  await nodes.start.onclick();
  nodes.camera.value = "1";
  await nodes.camera.onchange();
  await nodes.stop.onclick();
  assert.deepEqual(calls, ["2", "stop", "1", "stop"]);
});
test("network loss never confirms admission", async () => {
  const { nodes } = boot({
    fetch: async () => {
      throw Error("offline");
    },
  });
  await nodes.start.onclick();
  await nodes.scan("token");
  assert.equal(nodes.result.dataset.state, "network");
  assert.equal(nodes["verify-token"].disabled, false);
});
test("server failure or expired session cannot display success", async () => {
  const { nodes } = boot({ fetch: async () => ({ ok: false }) });
  await nodes.start.onclick();
  await nodes.scan("token");
  assert.equal(nodes.result.dataset.state, "server");
});
test("manual and camera scans share CSRF protected server response handling", async () => {
  let end;
  const posts = [];
  const { nodes } = boot({
    fetch: (url, options) => {
      posts.push([
        url,
        options.body.get("token"),
        options.body.get("csrf_token"),
      ]);
      return new Promise((resolve) => (end = resolve));
    },
  });
  nodes.manual.action = "/events/1/check-in";
  await nodes.start.onclick();
  const result = nodes.scan("first");
  assert.equal(nodes.result.dataset.state, "waiting");
  await nodes.scan("first");
  const reply = (result) => ({
    ok: true,
    headers: { get: () => "application/json" },
    json: async () => ({ result, name: "Jo", time: "08:14" }),
  });
  end(reply("admitted"));
  await result;
  assert.equal(nodes.result.dataset.state, "admitted");
  nodes["qr-token"].value = "second";
  nodes.manual.submit({ preventDefault() {}, stopPropagation() {} });
  end(reply("duplicate"));
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(nodes.result.dataset.state, "duplicate");
  assert.deepEqual(posts, [
    ["/events/1/check-in", "first", "csrf"],
    ["/events/1/check-in", "second", "csrf"],
  ]);
});
