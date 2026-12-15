import express from "express";
import { writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { drinks, newOrder, openOrders, updateOrder } from "./orders.js";

export function serve(file, port = 0) {
  const orders = openOrders(file);
  const app = express();
  app.disable("x-powered-by");
  app.use(express.json({ limit: "4kb" }));
  app.use(express.static(`${import.meta.dirname}/public`));
  app.get("/dm-sans.woff2", (_, res) => {
    res.sendFile(`${import.meta.dirname}/node_modules/@fontsource-variable/dm-sans/files/dm-sans-latin-wght-normal.woff2`);
  });
  app.get("/api/orders", (_, res) => {
    res.set("Cache-Control", "no-store").json({ drinks, orders: orders.list() });
  });
  app.post("/api/orders", (req, res) => {
    const parsed = newOrder.safeParse(req.body);
    if (!parsed.success) return res.status(400).json({ error: "Check the name and drink details." });
    res.status(201).json(orders.add(parsed.data));
  });
  app.patch("/api/orders/:id", (req, res) => {
    const parsed = updateOrder.safeParse(req.body);
    if (!parsed.success) return res.status(400).json({ error: "Check the order status." });
    const order = orders.change(req.params.id, parsed.data);
    if (!order) return res.status(409).json({ error: "This ticket changed. Refresh the queue." });
    res.json(order);
  });
  app.use((error, req, res, next) => {
    const code = error.status ?? 500;
    res.status(code).json({ error: code < 500 ? "Check your order details." : "Could not save. Try again." });
  });
  return app.listen(port, "127.0.0.1").on("close", orders.close);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const db = process.env.FINCH_DB || process.env.TWIGGLE_DB_PATH || "finch.sqlite";
  const server = serve(db, Number(process.env.PORT ?? 4310));
  server.on("listening", () => {
    const { port } = server.address();
    if (process.env.TWIGGLE_PORT_FILE) {
      writeFileSync(process.env.TWIGGLE_PORT_FILE, String(port), { flag: "wx" });
    }
    console.log(`http://127.0.0.1:${port}`);
  });
  const untilEOF = process.argv.includes("--until-eof");
  const stop = () => {
    // A guardian can request shutdown while the input pipe is still open.
    if (untilEOF) process.stdin.pause();
    if (server.listening) server.close();
  };
  process.once("SIGINT", stop);
  process.once("SIGTERM", stop);
  if (untilEOF) process.stdin.resume().once("end", stop);
}
