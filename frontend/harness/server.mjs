import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");
const REPO = path.resolve(ROOT, "..");
const PORT = 4173;

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json",
  ".css": "text/css; charset=utf-8",
};

function send(res, status, body, type) {
  res.writeHead(status, {
    "Content-Type": type || "text/plain",
    "Cache-Control": "no-store",
  });
  res.end(body);
}

const server = http.createServer((req, res) => {
  const url = new URL(req.url || "/", `http://127.0.0.1:${PORT}`);
  let rel = decodeURIComponent(url.pathname);
  if (rel === "/" || rel === "/harness" || rel === "/harness/") {
    rel = "/harness/index.html";
  }
  let filePath;
  if (rel.startsWith("/harness/")) {
    filePath = path.join(ROOT, rel.slice(1));
  } else if (rel.startsWith("/card/")) {
    filePath = path.join(
      REPO,
      "custom_components/robots_second_brain/www",
      rel.slice("/card/".length)
    );
  } else {
    return send(res, 404, "not found");
  }
  if (!fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
    return send(res, 404, `missing ${rel}`);
  }
  const ext = path.extname(filePath);
  send(res, 200, fs.readFileSync(filePath), MIME[ext] || "application/octet-stream");
});

server.listen(PORT, "127.0.0.1", () => {
  console.log(`frontend harness http://127.0.0.1:${PORT}/harness/`);
});
