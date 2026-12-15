const path = require("node:path");
const fs = require("fs");
const express = require("express");
const RateLimit = require("express-rate-limit");
const actuator = require("express-actuator");

const app = express();

// set up rate limiter: maximum of five requests per minute
const limiter = RateLimit({
  windowMs: 15 * 60 * 1000, // 15 minutes
  max: 100, // max 100 requests per windowMs
  // The Pico polls config.json every few seconds (90 per 15 min at a 10 s interval). Rate limiting it returns a
  // non-JSON 429 that the device cannot parse, so device endpoints are exempt.
  skip: (req) => req.path === "/config.json" || req.path === "/device-health",
});

// apply rate limiter to all requests
app.use(limiter);

app.use(express.json()); // for parsing application/json
app.use(express.urlencoded({ extended: true })); // for parsing application/x-www-form-urlencoded
app.use(actuator());

app.use((req, res, next) => {
  console.log(`${new Date().toISOString()} ${req.method} ${req.url} ${req.hostname}`);
  next();
});

app.get("/", (req, res) => {
  const options = {
    root: path.join(__dirname, "www"),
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

// Health reports from the Pico (boot, recovered from an outage, ...). Kept in memory; newest last.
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

app.use(express.static("www"));

function writeConfig(config) {
  try {
    fs.writeFileSync("www/config.json", config);
    // file written successfully
    return true;
  } catch (err) {
    console.error(err);
    return false;
  }
}

module.exports = app;
