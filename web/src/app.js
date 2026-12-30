const path = require("node:path");
const fs = require("node:fs");
const express = require("express");
const { rateLimit } = require("express-rate-limit");
const actuator = require("express-actuator");

function createApp({ configDir = path.join(__dirname, "../www") } = {}) {
  const app = express();
  const publicDir = path.join(__dirname, "../public");

  const limiter = rateLimit({
    windowMs: 15 * 60 * 1000,
    max: 100,
    // The Pico polls these endpoints frequently.
    skip: (req) => req.path === "/config.json" || req.path === "/device-health",
  });

  app.use(limiter);
  app.use(express.json());
  app.use(express.urlencoded({ extended: true }));
  app.use(actuator());

  app.use((req, res, next) => {
    console.log(`${new Date().toISOString()} ${req.method} ${req.url} ${req.hostname}`);
    next();
  });

  app.get("/", (req, res) => {
    const options = {
      root: publicDir,
      dotfiles: "deny",
      headers: {
        "x-timestamp": Date.now(),
        "x-sent": true,
        "Pragma": "no-cache",
        "Expires": "Thu, 1 Jan 1970 00:00:00 GMT",
        "Cache-Control": "max-age=0, no-store, no-cache, must-revalidate",
      },
    };
    res.sendFile("index.html", options);
  });

  app.post("/", (req, res) => {
    const json_req = JSON.stringify(req.body);

    if (json_req.trim().length === 0 || json_req === "{}") {
      console.log("Error empty payload");
      res.status(400).send({ success: false, reason: "empty payload" });
    }

    const retval = writeConfig(json_req);
    if (retval) {
      res.status(201).send({ success: true });
    } else {
      res.status(500).send({ success: false });
    }
  });

  const MAX_HEALTH_EVENTS = 100;
  const healthEvents = [];

  app.post("/device-health", (req, res) => {
    const body = req.body && typeof req.body === "object" ? req.body : {};
    const event = {
      received_at: new Date().toISOString(),
      event: String(body.event || "unknown").slice(0, 32),
      version: String(body.version || "").slice(0, 100),
      uptime_s: Number(body.uptime_s) || 0,
      failures: Number(body.failures) || 0,
      outage_s: Number(body.outage_s) || 0,
      last_error: body.last_error == null ? null : String(body.last_error).slice(0, 200),
      reset_cause: body.reset_cause == null ? null : Number(body.reset_cause),
      slow_frames: Number(body.slow_frames) || 0,
      max_frame_ms: Number(body.max_frame_ms) || 0,
    };
    healthEvents.push(event);
    if (healthEvents.length > MAX_HEALTH_EVENTS) healthEvents.shift();
    console.log(`HEALTH ${JSON.stringify(event)}`);
    res.status(201).send({ success: true });
  });

  app.get("/device-health", (req, res) => {
    res.send({ last: healthEvents[healthEvents.length - 1] || null, events: healthEvents });
  });

  app.use(express.static(configDir));
  app.use(express.static(publicDir));
  app.use(express.static(path.join(__dirname, "styles")));

  function writeConfig(config) {
    try {
      fs.writeFileSync(path.join(configDir, "config.json"), config);
      return true;
    } catch (err) {
      console.error(err);
      return false;
    }
  }

  return app;
}

module.exports = createApp;
