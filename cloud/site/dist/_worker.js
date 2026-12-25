export default {
  fetch(req, env) {
    return new URL(req.url).pathname === "/offline.webp" ? env.ASSETS.fetch(req) : env.GATE.fetch(req);
  },
};
