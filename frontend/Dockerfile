FROM node:20-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm install

COPY . .
RUN mkdir -p dist && npm run build

# Track the nginx *stable* branch (1.30.x), which only gets security/bug fixes. Pinning to the
# minor line (not a full patch) means every image rebuild picks up the newest patch release.
# 1.27.x is a retired mainline branch and no longer receives fixes, so don't go back to it.
FROM nginx:1.30-alpine

# Pull in Alpine package fixes (openssl, zlib, libxml2, ...) published after the base image was built.
RUN apk upgrade --no-cache

COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx-docker.conf /etc/nginx/conf.d/default.conf
COPY nginx-timing.conf /etc/nginx/conf.d/00-timing.conf
COPY nginx-hardening.conf /etc/nginx/conf.d/01-hardening.conf

EXPOSE 80
