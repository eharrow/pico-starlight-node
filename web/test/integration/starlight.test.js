const vm = require("node:vm");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const request = require("supertest");
const createApp = require("../../src/app");
const app = createApp();

it("loads animations and reports a failed update", async () => {
  const response = await request(app).get("/starlight.js");
  expect(response.status).toBe(200);

  const config = {
    current_animation: "spooky_rainbows",
    spooky_rainbows: {},
    colour_cycle: {},
  };
  let options;
  let changeHandler;
  let ajaxOptions;
  const select = {
    empty() {
      return this;
    },
    append(callback) {
      options = callback();
      return this;
    },
    change(callback) {
      changeHandler = callback;
      return this;
    },
    val: jest.fn().mockReturnValue("colour_cycle"),
  };
  const document = {};
  const $ = (element) => element === document ? { ready: (callback) => callback() } : select;
  $.getJSON = (_url, callback) => callback(config);
  $.each = (object, callback) => Object.entries(object).forEach(([key, value]) => callback(key, value));
  $.ajax = (_url, settings) => {
    ajaxOptions = settings;
  };
  const showToast = jest.fn();
  const Toastify = jest.fn(() => ({ showToast }));

  vm.runInNewContext(response.text, { $, document, Toastify, console });

  expect(options).toContain("<option value=\"spooky_rainbows\">👻 spooky rainbows</option>");
  expect(options).toContain("<option value=\"colour_cycle\">colour cycle</option>");
  expect(select.val).toHaveBeenCalledWith("spooky_rainbows");
  changeHandler();
  ajaxOptions.error(null, "error", "failed");
  expect(Toastify).toHaveBeenCalledWith(expect.objectContaining({ text: "Unable to send the change" }));
  expect(showToast).toHaveBeenCalled();
});

it.each([false, true])("offers shuffle once and saves its identifier (section present: %s)", async (hasSection) => {
  const response = await request(app).get("/starlight.js");
  const config = { current_animation: "fire", fire: { brightness: 1 } };
  if (hasSection) config.shuffle = {};
  let options;
  let changeHandler;
  let ajaxOptions;
  const select = {
    empty() {
      return this;
    },
    append(callback) {
      options = callback();
      return this;
    },
    change(callback) {
      changeHandler = callback;
      return this;
    },
    val: jest.fn().mockReturnValue("shuffle"),
  };
  const document = {};
  const $ = (element) => element === document ? { ready: (callback) => callback() } : select;
  $.getJSON = (_url, callback) => callback(config);
  $.each = (object, callback) => Object.entries(object).forEach(([key, value]) => callback(key, value));
  $.ajax = (_url, settings) => {
    ajaxOptions = settings;
  };

  vm.runInNewContext(response.text, { $, document, console });

  expect(options.match(/value="shuffle"/g)).toHaveLength(1);
  changeHandler();
  expect(JSON.parse(ajaxOptions.data)).toEqual({ ...config, current_animation: "shuffle" });
  expect(JSON.parse(ajaxOptions.data).fire).toEqual({ brightness: 1 });
});

it("displays emoji but persists plain animation IDs and their settings", async () => {
  const configDir = fs.mkdtempSync(path.join(os.tmpdir(), "starlight-labels-"));
  try {
    const config = {
      current_animation: "alternating_blinkies",
      spooky_rainbows: {},
      cheerlights: {},
      fire: {},
      snow: { snow_intensity: 0.0002 },
      sparkles: {},
      alternating_blinkies: { hue1: 40 },
      pulse: {},
      rainbows: {},
      tree: {},
      colour_cycle: { speed: 5 },
    };
    fs.writeFileSync(path.join(configDir, "config.json"), JSON.stringify(config));
    const isolatedApp = createApp({ configDir });
    const script = await request(isolatedApp).get("/starlight.js");
    const loaded = await request(isolatedApp).get("/config.json");
    let options;
    let changeHandler;
    let ajaxOptions;
    const select = {
      empty() {
        return this;
      },
      append(callback) {
        options = callback();
        return this;
      },
      change(callback) {
        changeHandler = callback;
        return this;
      },
      val: jest.fn().mockReturnValue("snow"),
    };
    const document = {};
    const $ = (element) => element === document ? { ready: (callback) => callback() } : select;
    $.getJSON = (_url, callback) => callback(loaded.body);
    $.each = (object, callback) => Object.entries(object).forEach(([key, value]) => callback(key, value));
    $.ajax = (_url, settings) => {
      ajaxOptions = settings;
    };

    vm.runInNewContext(script.text, { $, document, console });

    for (
      const [id, emoji] of [
        ["spooky_rainbows", "👻"],
        ["cheerlights", "🍻"],
        ["fire", "🔥"],
        ["snow", "❄️"],
        ["sparkles", "✨"],
        ["alternating_blinkies", "🔁️"],
        ["pulse", "💓"],
        ["rainbows", "🌈"],
        ["tree", "🎄"],
      ]
    ) {
      expect(options).toContain(`<option value="${id}">${emoji} ${id.replaceAll("_", " ")}</option>`);
    }
    expect(options).toContain("<option value=\"colour_cycle\">colour cycle</option>");
    expect(select.val).toHaveBeenCalledWith("alternating_blinkies");

    changeHandler();
    const expected = { ...config, current_animation: "snow" };
    expect(JSON.parse(ajaxOptions.data)).toEqual(expected);
    const saved = await request(isolatedApp)
      .post("/")
      .set("content-type", ajaxOptions.contentType)
      .send(ajaxOptions.data);
    expect(saved.status).toBe(201);
    const reloaded = await request(isolatedApp).get("/config.json");
    expect(reloaded.body).toEqual(expected);
    expect(reloaded.body[reloaded.body.current_animation]).toEqual(config.snow);
  } finally {
    fs.rmSync(configDir, { recursive: true, force: true });
  }
});
