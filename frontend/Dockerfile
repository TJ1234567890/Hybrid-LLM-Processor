# Dashboard image: runs the Vite dev server rather than a production
# nginx+static build -- deliberate choice for this project's purpose (spin
# up and look at it in a browser / iterate on it), not a production deploy.
# See README "Docker" section for the tradeoff.
FROM node:20-slim

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .

EXPOSE 5173

CMD ["npm", "run", "dev"]
