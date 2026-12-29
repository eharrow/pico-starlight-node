# Web service

The web service is a Node.js/Express app that serves the Plasma Kit control page on port `3000`. Build its CSS before running it.

## Build and run with Node.js

Install Node.js 18 or newer, then from this directory run:

```sh
npm ci
npm run build
node index.js
```

Open [http://localhost:3000](http://localhost:3000). Run the command from `web/`, since the service serves files from and writes configuration to the relative `www/` directory. The initial configuration is `www/config.json`.

## Deploy with Docker Compose

On the Raspberry Pi, install Docker Engine and the Docker Compose plugin. Clone the repository so its root `SAMPLE_CONFIG.json` remains one directory above `web/docker-compose.yml`, then from the repository root start the service:

```sh
docker compose -f web/docker-compose.yml up -d
```

Compose runs `gruffalo1/pico-starlight-node:latest`, publishes port `3000`, and mounts `SAMPLE_CONFIG.json` into the container as `/app/www/config.json`. The mount is writable so configuration changes made through the web page persist in the host file. Keep this file and the relative directory layout in place when deploying.

Open `http://<raspberry-pi-ip>:3000` from a device on the same network. To check the service health, visit `http://<raspberry-pi-ip>:3000/health`. To view logs or stop the service, run these commands from the repository root:

```sh
docker compose -f web/docker-compose.yml logs -f
docker compose -f web/docker-compose.yml down
```

To update to the latest published image:

```sh
docker compose -f web/docker-compose.yml pull
docker compose -f web/docker-compose.yml up -d
```

## Build a Docker image from source

From the repository root, build the image with the included Dockerfile:

```sh
docker build -t gruffalo1/pico-starlight-node:latest ./web
docker compose -f web/docker-compose.yml up -d
```

Tagging it with the image name used by Compose lets Compose run this local build. The Dockerfile installs build dependencies to compile the CSS, then removes development dependencies from the final image.
