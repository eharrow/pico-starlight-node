const request = require("supertest");
const app = require("../../server");

describe("Health", () => {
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
      expect(r.status).not.toBe(429);
    }
  });
});
