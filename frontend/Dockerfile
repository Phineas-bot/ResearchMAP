FROM node:24-alpine AS build

WORKDIR /app
RUN corepack enable
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
# Optional institution branding, read by Vite at build time (docs/design/ui-system.md).
ARG VITE_INSTITUTION_NAME=""
ARG VITE_INSTITUTION_LOGO_URL=""
ARG VITE_INSTITUTION_ACCENT=""
# The public homepage's introduction, contact address and policy links (RM-097).
ARG VITE_PUBLIC_INTRODUCTION=""
ARG VITE_PUBLIC_CONTACT_EMAIL=""
ARG VITE_PUBLIC_CONTACT_PHONE=""
ARG VITE_PUBLIC_CONTACT_ADDRESS=""
ARG VITE_PUBLIC_PRIVACY_URL=""
ARG VITE_PUBLIC_ACCESSIBILITY_URL=""
# The homepage photos (RM-114): JSON, see .env.example.
ARG VITE_PUBLIC_HERO_PHOTOS=""
ARG VITE_PUBLIC_INSIDE_PHOTO=""
RUN pnpm build

FROM nginxinc/nginx-unprivileged:1.28-alpine AS runtime
# The upload body limit at the proxy: SUBMISSION_MAX_BYTES plus 1 MB for the multipart
# envelope. The entrypoint writes the configuration from this template at start.
ENV SUBMISSION_PROXY_MAX_BODY=51m
COPY nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
