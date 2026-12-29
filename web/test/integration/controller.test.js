const request = require("supertest");
const createApp = require("../../src/app");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

describe("Controller", () => {
  let configDir;
  let app;
  const payload = {
    "current_animation": "spooky_rainbows",
    "spooky_rainbows": {
      "hue_start": 30,
      "hue_end": 140,
      "speed": 0.3,
    },
  };

  beforeAll(() => {
    configDir = fs.mkdtempSync(path.join(os.tmpdir(), "starlight-test-"));
    app = createApp({ configDir });
  });

  afterAll(() => {
    fs.rmSync(configDir, { recursive: true, force: true });
  });

  beforeEach(() => {
    fs.writeFileSync(path.join(configDir, "config.json"), JSON.stringify(payload));
  });

  describe("get", () => {
    it("should return 200 and the config json", async () => {
      const response = await request(app)
        .get("/config.json")
        .send();

      expect(response.status).toBe(200);
      expect(response.body).toHaveProperty("current_animation");
    });

    it("preserves config HEAD and conditional GET behavior", async () => {
      const get = await request(app).get("/config.json");
      expect(get.headers["content-type"]).toMatch(/^application\/json/);
      expect(get.headers["cache-control"]).toBe("public, max-age=0");
      expect(get.headers["accept-ranges"]).toBe("bytes");
      expect(get.headers.etag).toBeDefined();
      expect((await request(app).head("/config.json")).status).toBe(200);
      expect((await request(app).get("/config.json").set("If-None-Match", get.headers.etag)).status).toBe(304);
    });

    it("should return 200 and the landing page", async () => {
      const response = await request(app)
        .get("/")
        .send();

      expect(response.status).toBe(200);
      expect(response.text).toContain("<title>Starlight Settings</title>");
    });

    it("serves the CSS source and built stylesheet", async () => {
      expect((await request(app).get("/input.css")).status).toBe(200);
      const stylesheet = await request(app).get("/output.css");
      expect(stylesheet.status).toBe(200);
      expect(stylesheet.text).toContain(".bg-white");
      expect(stylesheet.text).toContain(".text-5xl");
      expect(stylesheet.text).toContain(".dark\\:bg-slate-950");
    });
  });

  describe("post config", () => {
    it("should return 201 and the result", async () => {
      const payload = {
        "current_animation": "solid_color",
        "solid_color": { "color": [255, 0, 0] },
      };
      const response = await request(app)
        .post("/")
        .set("content-type", "application/json")
        .send(payload);

      expect(response.status).toBe(201);
      expect(response.body).toHaveProperty("success", true);
      expect(JSON.parse(fs.readFileSync(path.join(configDir, "config.json"), "utf8"))).toEqual(payload);
      expect((await request(app).get("/config.json")).body).toEqual(payload);
    });

    it("should return 400 and the failed result for empty payload", async () => {
      const response = await request(app)
        .post("/")
        .set("content-type", "application/json")
        .send();

      expect(response.status).toBe(400);
      expect(response.body).toHaveProperty("success", false);
      expect(response.body).toHaveProperty("reason", "empty payload");
    });
  });
});
