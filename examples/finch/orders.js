import { DatabaseSync } from "node:sqlite";
import { z } from "zod";

export const drinks = ["Latte", "Flat white", "Americano", "Cappuccino", "Matcha", "Mocha"];
export const newOrder = z.strictObject({
  name: z.string().trim().min(1).max(32),
  drink: z.enum(drinks),
  style: z.enum(["Hot", "Iced"]),
  note: z.string().trim().max(80).default(""),
});
export const updateOrder = z.strictObject({
  status: z.enum(["queued", "ready"]),
  version: z.number().int().nonnegative(),
});

export function openOrders(file) {
  const db = new DatabaseSync(file);
  db.exec(`
    CREATE TABLE IF NOT EXISTS orders (
      id INTEGER PRIMARY KEY, name TEXT NOT NULL, drink TEXT NOT NULL,
      style TEXT NOT NULL, note TEXT NOT NULL, created INTEGER NOT NULL,
      status TEXT NOT NULL CHECK (status IN ('queued','ready')),
      version INTEGER NOT NULL DEFAULT 0
    )`);
  const insert = db.prepare(`INSERT INTO orders(name,drink,style,note,created,status)
    VALUES(?,?,?,?,?,?) RETURNING *`);
  if (!db.prepare("SELECT 1 FROM orders LIMIT 1").get()) {
    const seed = [
      ["Sam", "Americano", "Hot", "Extra shot", "ready"],
      ["Ivy", "Matcha", "Iced", "Light ice", "ready"],
      ["Maya", "Flat white", "Hot", "Oat milk"],
      ["Theo", "Latte", "Iced", "Vanilla · Half sweet"],
      ["Jo", "Cappuccino", "Hot", "Extra foam"],
      ["Rin", "Matcha", "Iced", "Almond milk"],
      ["Alex", "Americano", "Hot", ""],
      ["Nora", "Mocha", "Hot", "Decaf · No whip"],
    ];
    seed.forEach(([name, drink, style, note, status = "queued"], i) => {
      insert.get(name, drink, style, note, Date.now() - (seed.length - i) * 45000, status);
    });
  }
  const list = db.prepare("SELECT * FROM orders ORDER BY id");
  const update = db.prepare(`UPDATE orders SET status=?, version=version+1
    WHERE id=? AND version=? RETURNING *`);
  return {
    list: () => list.all(),
    add: ({ name, drink, style, note }) => insert.get(name, drink, style, note, Date.now(), "queued"),
    change: (id, { status, version }) => update.get(status, id, version),
    close: () => db.close(),
  };
}
