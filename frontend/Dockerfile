FROM node:22-alpine AS dependencies
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

FROM node:22-alpine AS builder
WORKDIR /app
ARG NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000/api/v1
ENV NEXT_PUBLIC_API_BASE_URL=$NEXT_PUBLIC_API_BASE_URL
COPY --from=dependencies /app/node_modules ./node_modules
COPY . .
RUN npm run build

FROM node:22-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production HOSTNAME=0.0.0.0 PORT=3000
RUN addgroup -S -g 10001 resumeai && adduser -S -u 10001 -G resumeai resumeai
COPY --from=builder --chown=resumeai:resumeai /app/.next/standalone ./
COPY --from=builder --chown=resumeai:resumeai /app/.next/static ./.next/static
COPY --from=builder --chown=resumeai:resumeai /app/public ./public
USER 10001:10001
EXPOSE 3000
CMD ["node", "server.js"]
