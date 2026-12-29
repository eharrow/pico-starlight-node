const request = require("supertest");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const createApp = require("../../src/app");

describe("Health", () => {
  let configDir;
  let app;

  beforeAll(() => {
    configDir = fs.mkdtempSync(path.join(os.tmpdir(), "starlight-health-"));
    fs.writeFileSync(path.join(configDir, "config.json"), "{}");
    app = createApp({ configDir });
  });

  afterAll(() => {
    fs.rmSync(configDir, { recursive: true, force: true });
  });

  it("records a report from the device and returns it", async () => {
    const post = await request(app)
      .post("/device-health")
      .send({ event: "recovered", version: "0.3.0", outage_s: 42, failures: 5, last_error: "ETIMEDOUT" });
    expect(post.status).toBe(201);

    const get = await request(app).get("/device-health");
    expect(get.status).toBe(200);
    expect(get.body.last).toMatchObject({ event: "recovered", outage_s: 42, failures: 5, last_error: "ETIMEDOUT" });
  });

  it("does not rate limit the device endpoints", async () => {
    for (let i = 0; i < 120; i++) {
      const r = await request(app).get("/config.json");
      expect(r.status).toBe(200);
    }
  });
});
