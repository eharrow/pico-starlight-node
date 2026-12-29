# syntax=docker/dockerfile:1

FROM balenalib/armv7hf-alpine-node:18-3.17 AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --include=dev
COPY tailwind.config.js ./
COPY src ./src
COPY public ./public
RUN npm run build

FROM balenalib/armv7hf-alpine-node:18-3.17 AS runtime
ENV NODE_ENV=production
WORKDIR /app
RUN apk add --no-cache curl
COPY package.json package-lock.json ./
RUN npm ci --omit=dev
COPY --from=build /app/src ./src
COPY --from=build /app/public ./public
COPY www/config.json ./www/config.json
CMD ["node", "src/index.js"]
