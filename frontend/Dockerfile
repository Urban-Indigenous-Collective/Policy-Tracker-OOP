FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

FROM node:22-alpine AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
ARG NEXT_PUBLIC_SITE_URL=https://policy.urbanindigenouscollective.org
ARG NEXT_PUBLIC_GTM_ID=GTM-59N7L9FD
ARG NEXT_PUBLIC_STATE_SUBSCRIBE_ENABLED=false
ARG NEXT_PUBLIC_REVIEW_WATER=on
ARG NEXT_PUBLIC_REVIEW_WATER_DURING_BILLS=on
ENV NEXT_PUBLIC_SITE_URL=$NEXT_PUBLIC_SITE_URL
ENV NEXT_PUBLIC_GTM_ID=$NEXT_PUBLIC_GTM_ID
ENV NEXT_PUBLIC_STATE_SUBSCRIBE_ENABLED=$NEXT_PUBLIC_STATE_SUBSCRIBE_ENABLED
ENV NEXT_PUBLIC_REVIEW_WATER=$NEXT_PUBLIC_REVIEW_WATER
ENV NEXT_PUBLIC_REVIEW_WATER_DURING_BILLS=$NEXT_PUBLIC_REVIEW_WATER_DURING_BILLS
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM node:22-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1
RUN addgroup --system --gid 1001 nodejs && adduser --system --uid 1001 nextjs
COPY --from=builder /app/public ./public
COPY --from=builder /app/package.json ./package.json
COPY --from=builder --chown=nextjs:nodejs /app/.next ./.next
COPY --from=builder /app/node_modules ./node_modules
USER nextjs
EXPOSE 3000
ENV PORT=3000
ENV HOSTNAME=0.0.0.0
CMD ["npm", "start"]
