const vm = require("node:vm");
const request = require("supertest");
const app = require("../../src/app")();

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
    empty() { return this; },
    append(callback) { options = callback(); return this; },
    change(callback) { changeHandler = callback; return this; },
    val: jest.fn().mockReturnValue("colour_cycle"),
  };
  const document = {};
  const $ = (element) => element === document ? { ready: (callback) => callback() } : select;
  $.getJSON = (_url, callback) => callback(config);
  $.each = (object, callback) => Object.entries(object).forEach(([key, value]) => callback(key, value));
  $.ajax = (_url, settings) => { ajaxOptions = settings; };
  const showToast = jest.fn();
  const Toastify = jest.fn(() => ({ showToast }));

  vm.runInNewContext(response.text, { $, document, Toastify, console });

  expect(options).toContain('<option value="spooky_rainbows">spooky rainbows</option>');
  expect(options).toContain('<option value="colour_cycle">colour cycle</option>');
  expect(select.val).toHaveBeenCalledWith("spooky_rainbows");
  changeHandler();
  ajaxOptions.error(null, "error", "failed");
  expect(Toastify).toHaveBeenCalledWith(expect.objectContaining({ text: "Unable to send the change" }));
  expect(showToast).toHaveBeenCalled();
});
